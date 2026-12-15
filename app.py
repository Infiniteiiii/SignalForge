"""Small research workspace; simulations are separate from any broker orders."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4
import queue
import threading
import tkinter as tk
from datetime import datetime, timezone, timedelta
from tkinter import filedialog, messagebox, ttk

ARTIFACT_DIRECTORY=Path(__file__).resolve().parent/'.cache'/'pipeline-results'

def file_sha256(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''): digest.update(chunk)
    return digest.hexdigest()


def ensure_local_ai():
    from ollama import MODEL
    from ollama_service import ensure_ready
    ensure_ready(MODEL)


def parse_rules_json(text):
    def no_duplicate_keys(pairs):
        result={}
        for key,value in pairs:
            if key in result: raise ValueError('Rule JSON contains a duplicate key: '+key)
            result[key]=value
        return result
    rules=json.loads(text,object_pairs_hook=no_duplicate_keys)
    if not isinstance(rules,dict): raise ValueError('Rules must be a JSON object.')
    return rules


def describe_rules(text):
    """Render supported structured rules for review without executing them."""
    try:
        from backtest import validate_rules
        rules=validate_rules(parse_rules_json(text))
        features={item['id']:('daily close' if item['kind']=='close' else str(item['window'])+'-day close average') for item in rules['features']}
        lines=['Features: '+', '.join(name+' = '+label for name,label in features.items())]
        for action in ('entry','exit'):
            rule=rules[action]
            clauses=[]
            for condition in rule['conditions']:
                right=condition['right']
                right_text=features[right]+' ('+right+')' if isinstance(right,str) else str(right['value'])
                clauses.append(features[condition['left']]+' ('+condition['left']+') '+condition['operator']+' '+right_text)
            lines.append(('Enter long' if action=='entry' else 'Exit to flat')+' when '+rule['combine']+' conditions hold: '+ '; '.join(clauses))
        lines.append('Starts flat; equality does not trigger a strict comparison; conflicting entry/exit stops the simulation.')
        return '\n'.join(lines)
    except (ValueError,TypeError,KeyError,ImportError) as exc:
        return 'Rule summary unavailable until the JSON is valid and supported: '+str(exc)


class ResearchApp:
    def __init__(self, window):
        self.window=window
        self.paper_path=None
        self.drafts={}
        self.structured_drafts={}
        self.workflow_runs={}
        self.evidence_reviews={}
        self.draft_sources={}
        self.proposals={}
        self.proposal_handoffs={}
        self.reviewed_candidates={}
        self.candidate_paths={}
        self.backtest_results={}
        self.loaded_run=None
        self.validation_report=None
        self.pipeline_run_path=None
        self.validation_report_path=None
        self.next_step=None
        self.busy=False
        self.paper_stop_hooks=[]
        window.protocol('WM_DELETE_WINDOW',self.close_application)
        self.messages=queue.Queue()
        self.progress_messages=queue.Queue()
        self.operation_token=None
        window.title('SignalForge — AI-Assisted Quant Research Platform')
        window.geometry('860x720')
        window.minsize(680,580)
        panel=ttk.Frame(window,padding=18); panel.pack(fill='both',expand=True)
        ttk.Label(panel,text='SignalForge',font=('Segoe UI',19,'bold')).pack(anchor='w')
        ttk.Label(panel,text='Paper → AI draft → Backtest → Paper trading',font=('Segoe UI',11)).pack(anchor='w',pady=(3,12))

        paper=ttk.LabelFrame(panel,text='1. Research paper',padding=10); paper.pack(fill='x',pady=(0,8))
        self.paper_label=tk.StringVar(value='No PDF selected')
        self.add_button=ttk.Button(paper,text='Choose PDF',command=self.choose_paper)
        self.add_button.pack(side='left')
        ttk.Label(paper,textvariable=self.paper_label,wraplength=620).pack(side='left',padx=10)

        research=ttk.LabelFrame(panel,text='2. Local AI draft',padding=10); research.pack(fill='x',pady=(0,8))
        research_row=ttk.Frame(research); research_row.pack(anchor='w')
        self.read_button=ttk.Button(research_row,text='Read with Ollama',command=self.read_paper)
        self.read_button.pack(side='left')
        self.view_button=ttk.Button(research_row,text='View draft',command=self.view_draft)
        self.view_button.pack(side='left',padx=(8,0))
        self.save_button=ttk.Button(research_row,text='Save draft',command=self.save_draft)
        self.save_button.pack(side='left',padx=(8,0))
        self.structured_button=ttk.Button(research_row,text='Structured interpretation',command=self.structured_dialog)
        self.structured_button.pack(side='left',padx=(8,0))

        future=ttk.LabelFrame(panel,text='3. Historical backtest',padding=10); future.pack(fill='x',pady=(0,8))
        actions=ttk.Frame(future); actions.pack(anchor='w')
        self.propose_button=ttk.Button(actions,text='Propose rules with Ollama',command=self.propose_backtest_rules)
        self.propose_button.pack(side='left')
        self.backtest_button=ttk.Button(actions,text='Review and backtest',command=self.review_backtest)
        self.backtest_button.pack(side='left',padx=(8,0))
        self.view_result_button=ttk.Menubutton(actions,text='Results')
        self.view_result_button.pack(side='left',padx=(8,0))
        result_menu=tk.Menu(self.view_result_button,tearoff=False)
        result_menu.add_command(label='View backtest',command=self.view_backtest_result)
        result_menu.add_command(label='Save backtest…',command=self.save_backtest_result)
        result_menu.add_command(label='Open saved backtest…',command=self.open_saved_result)
        result_menu.add_command(label='Open saved strategy proposal…',command=self.open_strategy_candidate)
        validation_menu=tk.Menu(result_menu,tearoff=False)
        validation_menu.add_command(label='Run on later data…',command=self.start_validation)
        validation_menu.add_command(label='View latest report',command=self.view_validation_report)
        validation_menu.add_command(label='Save latest report…',command=self.save_validation_report)
        validation_menu.add_command(label='Open saved report…',command=self.open_validation_report)
        result_menu.add_separator()
        result_menu.add_cascade(label='Validation',menu=validation_menu)
        self.view_result_button.configure(menu=result_menu)
        ttk.Label(future,text='AI proposals are unverified; review the exact rules.',wraplength=740).pack(anchor='w',pady=(4,0))

        paper_account=ttk.LabelFrame(panel,text='4. Alpaca paper account',padding=10)
        paper_account.pack(fill='x',pady=(0,8))
        ttk.Label(paper_account,text='Paper API key').grid(row=0,column=0,sticky='w')
        ttk.Label(paper_account,text='Paper API secret').grid(row=1,column=0,sticky='w')
        self.key=tk.StringVar(); self.secret=tk.StringVar()
        self.key_entry=ttk.Entry(paper_account,textvariable=self.key,show='*',width=28)
        self.key_entry.grid(row=0,column=1,sticky='w',padx=8,pady=2)
        self.secret_entry=ttk.Entry(paper_account,textvariable=self.secret,show='*',width=28)
        self.secret_entry.grid(row=1,column=1,sticky='w',padx=8,pady=2)
        self.check_button=ttk.Button(paper_account,text='Check paper account',command=self.check_paper_account)
        self.check_button.grid(row=0,column=2,rowspan=2,padx=10)
        self.preview_button=ttk.Menubutton(paper_account,text='Paper tools')
        self.preview_button.grid(row=0,column=3,rowspan=2,padx=4)
        paper_menu=tk.Menu(self.preview_button,tearoff=False)
        paper_menu.add_command(label='Read-only strategy preview…',command=self.preview_saved_strategy)
        paper_menu.add_command(label='Paper trading session…',command=self.paper_pilot_dialog)
        paper_menu.add_command(label='Monitor paper session…',command=self.paper_monitor_dialog)
        paper_menu.add_command(label='Stop and reconcile existing pilot…',command=self.recover_paper_pilot)
        self.preview_button.configure(menu=paper_menu)
        ttk.Label(paper_account,text='Credentials stay in memory and are cleared from these fields after use. Paper orders require a separate explicit pilot confirmation.',wraplength=740).grid(row=2,column=0,columnspan=3,sticky='w',pady=(6,0))

        self.next_button=ttk.Button(panel,text='Choose a PDF to begin',command=self.advance_pipeline,state='disabled')
        self.next_button.pack(anchor='w',pady=(0,6))
        self.status=tk.StringVar(value='Choose a paper or check your paper account.')
        ttk.Label(panel,textvariable=self.status,wraplength=800).pack(anchor='w',pady=(2,6))
        output=ttk.Frame(panel); output.pack(fill='both',expand=True)
        self.details=tk.Text(output,wrap='word',height=8,state='disabled')
        scroll=ttk.Scrollbar(output,orient='vertical',command=self.details.yview)
        self.details.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y'); self.details.pack(side='left',fill='both',expand=True)
        self.show_text('Choose a paper and create an AI draft. Backtesting supports only a limited set of daily rules; review the proposal against the paper. After validation, review a paper session with fixed limits: manual orders or explicitly approved, bounded automatic checks while this app stays open. Live trading is unavailable.')
        window.after(100,self.poll)

    def show_text(self, text):
        self.details.configure(state='normal'); self.details.delete('1.0','end')
        self.details.insert('1.0',text); self.details.configure(state='disabled')

    def _set_next(self,step,*,label=None):
        labels={'research':'Next: Read paper','proposal':'Next: Review research and propose',
                'backtest':'Next: Review and backtest','validation':'Next: Validate on later data',
                'paper':'Next: Review paper trading'}
        self.next_step=step
        self.next_button.configure(text=label or labels.get(step,'No next step ready'),
                                   state='normal' if step is not None and not self.busy else 'disabled')

    def advance_pipeline(self):
        if self.busy: return
        if self.next_step=='research': self.interpret_structured(use_retrieval=True)
        elif self.next_step=='proposal': self.propose_backtest_rules()
        elif self.next_step=='backtest': self.review_backtest()
        elif self.next_step=='validation': self.start_validation()
        elif self.next_step=='paper' and self.validation_report_path is not None:
            if not isinstance(self.validation_report,dict) or self.validation_report.get('conditions_met') is not True:
                self._set_next(None,label='Open a passing validation report first'); return
            self.paper_pilot_dialog(report_path=self.validation_report_path)

    def close_application(self):
        stopped=True
        for stop in list(self.paper_stop_hooks):
            if not stop(): stopped=False
        if not stopped:
            self.status.set('Could not confirm every local paper stop. Check the paper dashboard before closing.'); return
        if self.busy:
            self.status.set('Paper stop requested. Wait for the running operation to finish, then close again.'); return
        self.window.destroy()

    def _start(self, label, operation, done, on_error=None, with_progress=False):
        if self.busy: return
        self.busy=True
        self.next_button.configure(state='disabled')
        token=object(); self.operation_token=token
        for button in (self.add_button,self.read_button,self.view_button,self.save_button,self.structured_button,self.propose_button,self.backtest_button,self.view_result_button,self.check_button,self.preview_button): button.configure(state='disabled')
        self.status.set(label)
        def report(event):
            self.progress_messages.put((token,event))
        def worker():
            try: self.messages.put((done,operation(report) if with_progress else operation(),None,on_error))
            except Exception as exc: self.messages.put((done,None,exc,on_error))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        while True:
            try: token,event=self.progress_messages.get_nowait()
            except queue.Empty: break
            if token is not self.operation_token or not self.busy: continue
            from research_workflow import WorkflowProgress
            if isinstance(event,WorkflowProgress) and event.paper==self.paper_path:
                self.workflow_runs[event.paper]=event.checkpoint_path
                self.status.set(event.label)
        try: done,result,error,on_error=self.messages.get_nowait()
        except queue.Empty: pass
        else:
            self.busy=False
            for button in (self.add_button,self.read_button,self.view_button,self.save_button,self.structured_button,self.propose_button,self.backtest_button,self.view_result_button,self.check_button,self.preview_button): button.configure(state='normal')
            self.next_button.configure(state='normal' if self.next_step is not None else 'disabled')
            if error is not None:
                self.status.set('Operation stopped. Please try again.')
                message=str(error) if isinstance(error,ValueError) else 'The operation could not be completed. Please check the selected paper or connection and try again.'
                if on_error is not None: on_error(message)
                else: self.show_text(message)
            else:
                try: done(result)
                except (ValueError,TypeError,KeyError):
                    self.status.set('The response could not be displayed.')
                    self.show_text('The service returned an invalid response. Please try again.')
        self.window.after(100,self.poll)

    def choose_paper(self):
        if self.busy: return
        name=filedialog.askopenfilename(title='Choose research PDF',filetypes=[('PDF files','*.pdf')])
        if not name: return
        path=Path(name)
        if path.suffix.lower()!='.pdf' or not path.is_file():
            self.status.set('Choose an existing PDF file.'); return
        self.paper_path=path
        self.loaded_run=None; self.pipeline_run_path=None
        self.validation_report=None; self.validation_report_path=None
        self._set_next('research')
        self.paper_label.set(str(path))
        self.status.set('Paper selected. Read it with Ollama to create a draft.')
        self.show_text('Selected: '+str(path)+'\n\nThe file remains where it is. AI interpretation has not run yet.')

    def read_paper(self):
        if self.busy: return
        if self.paper_path is None:
            self.status.set('Choose a PDF first.'); return
        path=self.paper_path
        def operation():
            from paper_reader import extract_pdf
            from ollama import interpret
            before=file_sha256(path)
            ensure_local_ai()
            draft=interpret(extract_pdf(path))
            if file_sha256(path)!=before: raise ValueError('The PDF changed while it was being read. Please try again.')
            return draft,before
        def done(result):
            draft,paper_hash=result
            if self.paper_path!=path: raise ValueError('The selected paper changed. Please read it again.')
            if not isinstance(draft,str) or not draft.strip(): raise ValueError('Ollama returned an empty draft.')
            self.drafts[path]=draft
            self.draft_sources[path]=paper_hash
            self.proposals.pop(path,None)
            self.proposal_handoffs.pop(path,None)
            self.reviewed_candidates.pop(path,None); self.candidate_paths.pop(path,None)
            self.view_draft()
            self._set_next('proposal')
        self._start('Reading the paper with Ollama…',operation,done)

    def view_draft(self):
        if self.busy: return
        draft=self.drafts.get(self.paper_path)
        if draft is None:
            self.status.set('Read the selected paper with Ollama first.'); return
        self.status.set('AI draft ready. Review it against the paper; save it to keep it.')
        self.show_text('AI draft for: '+str(self.paper_path)+'\nUnverified; compare every claim with the paper.\n\n'+draft+'\n\nNo backtest or trade has been run.')

    def save_draft(self):
        if self.busy: return
        draft=self.drafts.get(self.paper_path)
        if draft is None:
            self.status.set('Read the selected paper with Ollama first.'); return
        name=filedialog.asksaveasfilename(title='Save AI draft',defaultextension='.txt',filetypes=[('Text files','*.txt')])
        if not name: return
        path=Path(name)
        if path.suffix.lower()!='.txt':
            self.status.set('Choose a .txt filename for the draft.'); return
        try:
            with path.open('x',encoding='utf-8') as stream:
                stream.write('Research paper: '+str(self.paper_path)+'\nAI draft: unverified; review against the paper.\n\n'+draft+'\n')
        except FileExistsError:
            self.status.set('That file already exists. Choose a new filename; nothing was overwritten.'); return
        except OSError:
            self.status.set('The draft could not be fully saved. Check the location and try a new filename.'); return
        self.status.set('Draft saved: '+str(path))

    def structured_dialog(self):
        if self.busy: return
        dialog=tk.Toplevel(self.window); dialog.title('Structured interpretation'); dialog.geometry('560x320'); dialog.minsize(530,300)
        ttk.Label(dialog,text='Create or reopen a structured interpretation of the selected PDF. Claims and page references need your review. This does not run a backtest.',wraplength=480).pack(anchor='w',padx=14,pady=12)
        use_retrieval=tk.BooleanVar(dialog,value=True)
        ttk.Checkbutton(dialog,text='Find relevant source passages locally before interpreting',variable=use_retrieval).pack(anchor='w',padx=14)
        ttk.Label(dialog,text='Selected excerpts may omit details. Uncheck to use the existing full-paper interpretation.',wraplength=490).pack(anchor='w',padx=14,pady=4)
        row=ttk.Frame(dialog); row.pack(anchor='w',padx=14,pady=4)
        def generate():
            selected=use_retrieval.get()
            dialog.destroy()
            self.interpret_structured(use_retrieval=selected)
        ttk.Button(row,text='Generate',command=generate).pack(side='left',padx=(0,8))
        ttk.Button(row,text='Resume workflow',command=lambda:(dialog.destroy(),self.resume_research())).pack(side='left',padx=(0,8))
        saved_row=ttk.Frame(dialog); saved_row.pack(anchor='w',padx=14,pady=4)
        for label,action in (('View',self.view_structured),('Save',self.save_structured),('Open',self.open_structured),('Check sources',self.check_sources)):
            ttk.Button(saved_row,text=label,command=lambda fn=action:(dialog.destroy(),fn())).pack(side='left',padx=(0,8))
        ttk.Label(dialog,text='Resume continues the last run for this PDF, or opens its saved workflow after restarting the app. Results appear in the main window.',wraplength=480).pack(anchor='w',padx=14,pady=12)

    def check_sources(self):
        if self.busy: return
        paper=self.paper_path; bound=self.structured_drafts.get(paper)
        if paper is None or bound is None:
            self.status.set('Choose the PDF and generate or open its structured interpretation first.'); return
        bound=json.loads(json.dumps(bound))
        def operation():
            from source_bundle import build_source
            from source_evidence import new_review,validate_review
            source=build_source(paper)
            review=new_review(source,bound)
            key=(paper,review['spec_sha256'],json.dumps(review['source'],sort_keys=True))
            saved=self.evidence_reviews.get(key)
            if saved is not None: review=validate_review(saved,source,bound)
            return source,review,key
        def done(value):
            if self.paper_path!=paper or self.structured_drafts.get(paper)!=bound:
                self.status.set('The selected paper or interpretation changed. Open source review again.'); return
            source,review,key=value
            self.evidence_reviews[key]=json.loads(json.dumps(review))
            self.show_source_review(paper,bound,source,review,key)
        self._start('Preparing physical-page passages for source review…',operation,done)

    def show_source_review(self,paper,bound,source,review,key):
        shell=tk.Toplevel(self.window); shell.title('Compare claims with source passages'); shell.geometry('1020x850')
        canvas=tk.Canvas(shell,highlightthickness=0); scroll=ttk.Scrollbar(shell,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); canvas.pack(side='left',fill='both',expand=True)
        panel=ttk.Frame(canvas,padding=14); item=canvas.create_window((0,0),window=panel,anchor='nw')
        panel.bind('<Configure>',lambda _event:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda event:canvas.itemconfigure(item,width=event.width))
        ttk.Label(panel,text='Compare each claim with the paper',font=('Segoe UI',14,'bold')).pack(anchor='w')
        ttk.Label(panel,text=str(paper),wraplength=950).pack(anchor='w',pady=4)
        ttk.Label(panel,text='Choose a claim, read a whole source passage and record your own judgment. Exact text checks its location, not whether the claim is true. Text extraction can omit or reorder tables/equations; compare the original PDF.',wraplength=950).pack(anchor='w',pady=4)
        state={'source':source,'review':review,'key':key,'passages':[],'dirty':False}
        message=tk.StringVar(value='Choose a claim. Judgments remain local until you save the source review.')
        ttk.Label(panel,textvariable=message,wraplength=950).pack(anchor='w',pady=4)
        claims_frame=ttk.LabelFrame(panel,text='1. Interpretation claims',padding=6); claims_frame.pack(fill='x',pady=4)
        claims=tk.Listbox(claims_frame,height=5,exportselection=False)
        claim_scroll=ttk.Scrollbar(claims_frame,orient='vertical',command=claims.yview)
        claims.configure(yscrollcommand=claim_scroll.set); claim_scroll.pack(side='right',fill='y'); claims.pack(fill='x')
        for index,claim in enumerate(bound['spec']['claims'],1): claims.insert('end',str(index)+'. '+claim['topic']+' - '+claim['status'].replace('_',' '))
        def text_box(height,editable=False):
            frame=ttk.Frame(panel);frame.pack(fill='x',pady=3)
            widget=tk.Text(frame,height=height,wrap='word',state='normal' if editable else 'disabled')
            bar=ttk.Scrollbar(frame,orient='vertical',command=widget.yview)
            widget.configure(yscrollcommand=bar.set);bar.pack(side='right',fill='y');widget.pack(side='left',fill='x',expand=True)
            return widget
        claim_text=text_box(4)
        row=ttk.Frame(panel); row.pack(fill='x',pady=4)
        query=tk.StringVar()
        ttk.Label(row,text='Keywords').pack(side='left'); ttk.Entry(row,textvariable=query,width=35).pack(side='left',padx=6)
        passage_list=tk.Listbox(panel,height=4,exportselection=False)
        passage_list.pack(fill='x',pady=3)
        passage_label=tk.StringVar(value='No passage selected')
        ttk.Label(panel,textvariable=passage_label,wraplength=950).pack(anchor='w')
        quote=text_box(8)
        judgments=tk.StringVar(value='Unclear')
        judgment_row=ttk.Frame(panel); judgment_row.pack(anchor='w',pady=4)
        ttk.Label(judgment_row,text='Your judgment').pack(side='left')
        ttk.Combobox(judgment_row,textvariable=judgments,values=('Supports','Contradicts','Unclear'),state='readonly',width=16).pack(side='left',padx=6)
        ttk.Label(panel,text='Your notes (optional, up to 2,000 characters)').pack(anchor='w')
        notes=text_box(3,editable=True)
        def show(widget,text):
            widget.configure(state='normal'); widget.delete('1.0','end'); widget.insert('1.0',text); widget.configure(state='disabled')
        def selected_claim():
            choice=claims.curselection()
            return choice[0]+1 if choice else None
        def selected_passage():
            choice=passage_list.curselection()
            return state['passages'][choice[0]] if choice else None
        def context():
            if self.paper_path!=paper or self.structured_drafts.get(paper)!=bound:
                raise ValueError('The selected PDF or interpretation changed. Reopen source review.')
            if self.evidence_reviews.get(state['key'])!=state['review']:
                raise ValueError('This review changed in another window. Reopen it before editing.')
            if file_sha256(paper)!=state['source'].document_sha256:
                raise ValueError('The PDF changed. Reopen it and review its source again.')
        def choose_passage(_event=None):
            passage=selected_passage()
            if passage is None:
                show(quote,''); passage_label.set('No passage selected'); return
            passage_label.set('Physical PDF page '+str(passage.page)+'. The whole displayed passage will be recorded.')
            show(quote,passage.text)
            match=next((finding for finding in state['review']['findings'] if (finding['claim_index'],finding['chunk_id'])==(selected_claim(),passage.chunk_id)),None)
            judgments.set(match['relation'].title() if match else 'Unclear')
            notes.delete('1.0','end');notes.insert('1.0',match['notes'] if match else '')
        def passages(cited=True):
            index=selected_claim()
            if index is None: message.set('Choose an interpretation claim first.'); return
            from source_bundle import find_passages
            try:
                pages=bound['spec']['claims'][index-1]['pages'] if cited else None
                found=find_passages(state['source'],query='' if cited else query.get(),pages=pages,limit=30)
                if cited:
                    lookup={item.chunk_id:item for item in state['source'].chunks}
                    recorded=[lookup[finding['chunk_id']] for finding in state['review']['findings'] if finding['claim_index']==index]
                    included={item.chunk_id for item in recorded}
                    found=(recorded+[item for item in found if item.chunk_id not in included])[:30]
            except ValueError as exc: message.set(str(exc)); return
            state['passages']=found; passage_list.delete(0,'end')
            for number,passage in enumerate(found,1):
                passage_list.insert('end',str(number)+'. Page '+str(passage.page)+' - '+passage.text.replace('\n',' ')[:90])
            if found:
                passage_list.selection_set(0);choose_passage()
                message.set(('Recorded passages first, then up to 30 passages on AI-suggested pages. ' if cited else 'Keyword-overlap candidates across the whole PDF; this is not semantic retrieval. ')+str(len(found))+' passage(s) shown.')
            else:
                choose_passage()
                message.set('No passages found. Suggested pages can be missing or blank; try keywords across all pages and check the original PDF.')
        def update_claim_text():
            index=selected_claim()
            if index is None: return
            claim=bound['spec']['claims'][index-1]
            recorded=[finding for finding in state['review']['findings'] if finding['claim_index']==index]
            show(claim_text,claim['statement']+'\nAI-suggested physical pages: '+(', '.join(map(str,claim['pages'])) or 'none')+'\nRecorded user judgments: '+str(len(recorded))+' / 5. Claim status stays unverified.')
            return index
        def choose_claim(_event=None):
            if update_claim_text() is not None: passages()
        ttk.Button(row,text='Show cited pages',command=lambda:passages(True)).pack(side='left',padx=4)
        ttk.Button(row,text='Search all pages',command=lambda:passages(False)).pack(side='left',padx=4)
        claims.bind('<<ListboxSelect>>',choose_claim);passage_list.bind('<<ListboxSelect>>',choose_passage)
        def publish(review):
            state['review']=review; state['dirty']=True
            self.evidence_reviews[state['key']]=json.loads(json.dumps(review))
        def record():
            if self.busy: return
            index=selected_claim(); passage=selected_passage()
            if index is None or passage is None: message.set('Choose a claim and a whole source passage first.'); return
            try:
                context()
                from source_evidence import add_finding
                updated=add_finding(state['review'],state['source'],bound,claim_index=index,chunk_id=passage.chunk_id,relation=judgments.get().lower(),notes=notes.get('1.0','end-1c'))
            except (ValueError,OSError) as exc: message.set(str(exc) if isinstance(exc,ValueError) else 'The PDF could not be checked.'); return
            publish(updated);update_claim_text()
            message.set('User judgment recorded in memory. Save the source review to keep it. This does not approve a strategy or change its rules.')
        actions=ttk.Frame(panel);actions.pack(anchor='w',pady=4)
        ttk.Button(actions,text='Record / update judgment',command=record).pack(side='left')
        def remove():
            if self.busy: return
            index=selected_claim();passage=selected_passage()
            if index is None or passage is None: message.set('Choose a claim and passage first.'); return
            try:
                context()
                from source_evidence import remove_finding
                publish(remove_finding(state['review'],state['source'],bound,claim_index=index,chunk_id=passage.chunk_id))
                judgments.set('Unclear');notes.delete('1.0','end');update_claim_text()
                message.set('Selected user judgment removed in memory. Save a new review file to keep this version.')
            except (ValueError,OSError) as exc: message.set(str(exc) if isinstance(exc,ValueError) else 'The PDF could not be checked.')
        ttk.Button(actions,text='Remove selected judgment',command=remove).pack(side='left',padx=8)
        def save():
            if self.busy: return
            try: context()
            except (ValueError,OSError) as exc: message.set(str(exc) if isinstance(exc,ValueError) else 'The PDF could not be checked.'); return
            name=filedialog.asksaveasfilename(parent=shell,title='Save private source review',defaultextension='.json',initialfile='signalforge-source-review.json',filetypes=[('JSON files','*.json')])
            if not name: return
            if Path(name).suffix.lower()!='.json': message.set('Choose a .json filename.'); return
            snapshot=json.loads(json.dumps(state['review']))
            def operation():
                from source_evidence import save_review
                try: save_review(name,snapshot,pdf_path=paper,bound=bound)
                except FileExistsError: raise ValueError('That review file exists; choose a new name. Nothing was overwritten.') from None
            def done(_value): state['dirty']=False;message.set('Source review saved: '+str(name))
            self._start('Rechecking exact passages and saving the private review…',operation,done,on_error=message.set)
        def open_saved():
            if self.busy: return
            try: context()
            except (ValueError,OSError) as exc: message.set(str(exc) if isinstance(exc,ValueError) else 'The PDF could not be checked.'); return
            name=filedialog.askopenfilename(parent=shell,title='Open source review for this PDF and interpretation',filetypes=[('JSON files','*.json')])
            if not name: return
            def operation():
                from source_evidence import load_review
                return load_review(name,pdf_path=paper,bound=bound)
            def done(value):
                if self.paper_path!=paper or self.structured_drafts.get(paper)!=bound:
                    message.set('The selected paper or interpretation changed. Reopen source review.'); return
                loaded,current=value
                state['source']=current;state['review']=loaded;state['dirty']=False
                state['key']=(paper,loaded['spec_sha256'],json.dumps(loaded['source'],sort_keys=True))
                self.evidence_reviews[state['key']]=json.loads(json.dumps(loaded))
                choose_claim();message.set('Saved review reopened after checking the PDF, interpretation and each exact passage. Judgments remain user assertions.')
            self._start('Rebuilding the PDF and checking the saved source review…',operation,done,on_error=message.set)
        ttk.Button(actions,text='Save source review',command=save).pack(side='left',padx=8)
        ttk.Button(actions,text='Open saved review',command=open_saved).pack(side='left',padx=8)
        ttk.Label(panel,text='Saved reviews contain selected source text and your notes; keep them private. Notes support manual research review and are not yet inputs to model proposals or backtest rules. Save before closing or replacing this view to keep a durable copy.',wraplength=950).pack(anchor='w',pady=6)
        def close():
            if self.busy: message.set('Wait for the current operation to finish before closing.'); return
            shell.destroy()
        shell.protocol('WM_DELETE_WINDOW',close)
        if bound['spec']['claims']:
            claims.selection_set(0);choose_claim()

    def interpret_structured(self, *, use_retrieval=False):
        if self.busy: return
        paper=self.paper_path
        if paper is None: self.status.set('Choose a PDF first.'); return
        def operation(report=None):
            if use_retrieval:
                from research_workflow import start_research
                return start_research(paper,progress=report)
            from paper_reader import extract_pdf_with_page_count
            from ollama import interpret_structured
            from strategy_spec import bind_strategy_spec
            before=file_sha256(paper)
            text,pages=extract_pdf_with_page_count(paper)
            ensure_local_ai()
            spec=interpret_structured(text,page_count=pages)
            if file_sha256(paper)!=before: raise ValueError('The PDF changed while it was being interpreted. Please try again.')
            return bind_strategy_spec(spec,source_sha256=before,page_count=pages)
        def done(result):
            if self.paper_path!=paper: raise ValueError('The selected paper changed. Please try again.')
            if use_retrieval:
                self._show_workflow(paper,result); return
            bound=result
            self.workflow_runs.pop(paper,None)
            self.structured_drafts[paper]=bound
            self._show_structured(paper,bound)
            self._set_next('proposal')
        self._start('Starting the saved research workflow…' if use_retrieval else 'Creating an unverified paper interpretation…',
                    operation,done,on_error=self._workflow_error if use_retrieval else None,with_progress=use_retrieval)

    def _workflow_error(self,message):
        self.status.set('Research paused. Follow the next action shown below.')
        self.show_text(message)

    def _show_workflow(self,paper,result):
        if self.paper_path!=paper or result.status!='awaiting_review':
            raise ValueError('The research result does not match the current review step.')
        self.workflow_runs[paper]=result.checkpoint_path
        self.structured_drafts[paper]=result.bound_spec
        self._show_structured(paper,result.bound_spec)
        self._set_next('proposal')
        self.status.set('Research ready for your review. Progress saved locally; no backtest or order was started.')

    def resume_research(self):
        if self.busy: return
        paper=self.paper_path
        if paper is None: self.status.set('Choose the matching PDF first.'); return
        path=self.workflow_runs.get(paper)
        if path is None or not path.is_file():
            from research_workflow import DEFAULT_DIRECTORY
            name=filedialog.askopenfilename(title='Resume saved research workflow',initialdir=str(DEFAULT_DIRECTORY),filetypes=[('Research workflow','*.json')])
            if not name: return
            path=Path(name)
        def operation(report):
            from research_workflow import resume_research
            return resume_research(paper,path,progress=report)
        self._start('Checking and resuming saved research…',operation,
                    lambda result:self._show_workflow(paper,result),on_error=self._workflow_error,with_progress=True)

    def _checked_structured(self, paper, bound):
        from paper_reader import extract_pdf_with_page_count
        from strategy_spec import verify_bound_spec
        before=file_sha256(paper)
        _,pages=extract_pdf_with_page_count(paper)
        if file_sha256(paper)!=before: raise ValueError('The PDF changed during verification. Please try again.')
        return verify_bound_spec(bound,source_sha256=before,page_count=pages)

    def _show_structured(self,paper,bound):
        from strategy_spec import strategy_spec_warnings, NOTICE
        spec=bound['spec']
        lines=['AI interpretation for: '+str(paper), NOTICE, 'UNVERIFIED: compare every claim and page reference with the original PDF. This is not an executable strategy or backtest.', 'Title: '+str(spec['title'] or 'Not identified')]
        if bound.get('notice')!=NOTICE:
            lines.append('Saved generation note (unverified): '+bound['notice'])
        for claim in spec['claims']:
            pages=', '.join(str(page) for page in claim['pages']) or 'not provided'
            lines.append(claim['topic']+' — '+claim['status'].replace('_',' ')+' — physical PDF pages: '+pages+'\n'+claim['statement'])
        warnings=strategy_spec_warnings(spec)
        if warnings: lines.append('Review notes:\n'+'\n'.join(warnings))
        self.status.set('Paper interpretation ready for review; page references are unverified.')
        self.show_text('\n\n'.join(lines))

    def view_structured(self):
        if self.busy: return
        paper=self.paper_path; bound=self.structured_drafts.get(paper)
        if bound is None: self.status.set('Interpret this PDF or open an interpretation first.'); return
        def done(checked):
            if self.paper_path!=paper or self.structured_drafts.get(paper)!=bound: raise ValueError('The selected paper or interpretation changed.')
            self._show_structured(paper,checked)
        self._start('Checking the interpretation against the selected PDF…',lambda:self._checked_structured(paper,bound),done)

    def save_structured(self):
        if self.busy: return
        paper=self.paper_path; bound=self.structured_drafts.get(paper)
        if bound is None: self.status.set('Interpret this PDF or open an interpretation first.'); return
        name=filedialog.asksaveasfilename(title='Save paper interpretation',defaultextension='.json',filetypes=[('JSON files','*.json')])
        if not name: return
        target=Path(name)
        if target.suffix.lower()!='.json': self.status.set('Choose a .json filename.'); return
        def operation():
            checked=self._checked_structured(paper,bound)
            try:
                with target.open('x',encoding='utf-8') as stream: json.dump(checked,stream,indent=2,ensure_ascii=False,allow_nan=False)
            except FileExistsError: raise ValueError('That file exists; choose a new name. Nothing was overwritten.') from None
            return target
        def done(path): self.status.set('Interpretation saved: '+str(path))
        self._start('Checking and saving the interpretation…',operation,done)

    def open_structured(self):
        if self.busy: return
        paper=self.paper_path
        if paper is None: self.status.set('Choose the matching PDF first.'); return
        name=filedialog.askopenfilename(title='Open paper interpretation',filetypes=[('JSON files','*.json')])
        if not name: return
        def operation():
            path=Path(name)
            if path.stat().st_size>2_000_000: raise ValueError('The interpretation file is too large.')
            return self._checked_structured(paper,parse_rules_json(path.read_text(encoding='utf-8')))
        def done(bound):
            if self.paper_path!=paper: raise ValueError('The selected PDF changed. Try again.')
            self.structured_drafts[paper]=bound
            self._show_structured(paper,bound)
            self._set_next('proposal')
        self._start('Checking the saved interpretation and PDF…',operation,done)

    def propose_backtest_rules(self):
        if self.busy: return
        paper=self.paper_path; paper_hash=self.draft_sources.get(paper)
        if paper is not None and self.structured_drafts.get(paper) is not None:
            self.propose_from_interpretation(paper,self.structured_drafts[paper]); return
        if paper is None or self.drafts.get(paper) is None or paper_hash is None:
            self.status.set('Choose a paper and create its Ollama draft first.'); return
        def operation():
            from paper_reader import extract_pdf
            from ollama import propose_rules
            if file_sha256(paper)!=paper_hash: raise ValueError('The PDF changed since the AI draft. Read it again.')
            ensure_local_ai()
            proposal=propose_rules(extract_pdf(paper))
            if file_sha256(paper)!=paper_hash: raise ValueError('The PDF changed during the proposal. No rules were kept.')
            if (not isinstance(proposal,dict) or set(proposal)!={'supported','rules','missing'} or
                type(proposal['supported']) is not bool or not isinstance(proposal['missing'],list) or
                any(not isinstance(item,str) for item in proposal['missing']) or
                (proposal['rules'] is not None and not isinstance(proposal['rules'],dict))):
                raise ValueError('The rule proposal has an invalid format.')
            return proposal
        def done(proposal):
            if self.paper_path!=paper or self.draft_sources.get(paper)!=paper_hash:
                raise ValueError('The selected paper changed. Create the proposal again.')
            self.proposals[paper]=json.loads(json.dumps(proposal))
            self.proposal_handoffs.pop(paper,None)
            self.reviewed_candidates.pop(paper,None); self.candidate_paths.pop(paper,None)
            state='Ready for human review' if proposal['supported'] and not proposal['missing'] and isinstance(proposal['rules'],dict) else 'Not ready for backtesting'
            self.status.set(state+': compare the proposed rules with the paper.')
            self.show_text('AI rule proposal — unverified and not executable code.\n\n'+json.dumps(proposal,indent=2,ensure_ascii=False)+'\n\nReview every rule and missing item against the paper. Unsupported or incomplete proposals cannot be run.')
            self._set_next('backtest' if proposal['supported'] and not proposal['missing'] else None,label=None if proposal['supported'] and not proposal['missing'] else 'Proposal needs unsupported or missing rules resolved')
        self._start('Asking Ollama for a structured rule proposal…',operation,done)

    def propose_from_interpretation(self,paper,bound):
        if self.busy: return
        dialog=tk.Toplevel(self.window); dialog.title('Review research before proposing rules'); dialog.geometry('800x670')
        ttk.Label(dialog,text='Compare the interpretation and its unknowns with the PDF. This review allows a strategy proposal; the exact rules, data and assumptions still need a separate backtest review.',wraplength=740).pack(anchor='w',padx=14,pady=10)
        frame=ttk.Frame(dialog); frame.pack(fill='both',expand=True,padx=14)
        text=tk.Text(frame,wrap='word',height=12)
        scroll=ttk.Scrollbar(frame,orient='vertical',command=text.yview); text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y'); text.pack(fill='both',expand=True)
        text.insert('1.0',json.dumps(bound['spec'],indent=2,ensure_ascii=False)); text.configure(state='disabled')
        ttk.Button(dialog,text='Compare with source passages',command=self.check_sources).pack(anchor='w',padx=14,pady=5)
        ttk.Label(dialog,text='Record what you reviewed and how missing information affects the proposed test (at least 40 characters):',wraplength=740).pack(anchor='w',padx=14)
        notes=tk.Text(dialog,wrap='word',height=4); notes.pack(fill='x',padx=14,pady=5)
        has_unknowns=any(claim['status']=='unknown' for claim in bound['spec']['claims'])
        unknowns=tk.BooleanVar(dialog,value=not has_unknowns); confirmed=tk.BooleanVar(dialog,value=False)
        if has_unknowns: ttk.Checkbutton(dialog,text='I reviewed the unknowns and described their effects in my notes.',variable=unknowns).pack(anchor='w',padx=14)
        ttk.Checkbutton(dialog,text='I reviewed this interpretation against the paper for creating a proposal.',variable=confirmed).pack(anchor='w',padx=14,pady=5)
        message=tk.StringVar(dialog,value='Research review is not trading approval.')
        ttk.Label(dialog,textvariable=message,wraplength=740).pack(anchor='w',padx=14,pady=4)
        def generate():
            if self.busy: return
            if self.paper_path!=paper or self.structured_drafts.get(paper)!=bound:
                message.set('The selected paper or interpretation changed. Reopen this review.'); return
            if not confirmed.get() or not unknowns.get() or len(notes.get('1.0','end').strip())<40:
                message.set('Add your review notes and confirm the research and unknowns review first.'); return
            review_notes=notes.get('1.0','end').strip()
            dialog.destroy()
            self._generate_reviewed_candidate(paper,bound,review_notes)
        ttk.Button(dialog,text='Create strategy proposal',command=generate).pack(pady=8)

    def _generate_reviewed_candidate(self,paper,bound,review_notes):
        def operation():
            from research_bridge import review_research,generate_candidate,save_candidate
            checked=self._checked_structured(paper,bound)
            review=review_research(paper,checked,notes=review_notes,confirmed=True,unknowns_reviewed=True)
            candidate=generate_candidate(review)
            return candidate,save_candidate(candidate)
        def done(value):
            if self.paper_path!=paper or self.structured_drafts.get(paper)!=bound:
                raise ValueError('The selected paper or interpretation changed. Please try again.')
            self._accept_candidate(paper,*value)
        self._start('Creating and saving a proposal from the reviewed research…',operation,done)

    def _accept_candidate(self,paper,candidate,path):
        result=candidate['proposal_result']; bound=result['handoff']['bound_spec']; proposal=result['proposal']
        if self.paper_path!=paper: raise ValueError('The selected paper changed.')
        self.structured_drafts[paper]=bound
        self.reviewed_candidates[paper]=candidate; self.candidate_paths[paper]=Path(path)
        self.proposals[paper]=json.loads(json.dumps(proposal)); self.proposal_handoffs[paper]=json.loads(json.dumps(result))
        ready=proposal['supported'] and not proposal['missing'] and isinstance(proposal['rules'],dict)
        self._set_next('backtest' if ready else None,label=None if ready else 'Proposal is not ready for backtesting')
        self.status.set('Proposal saved. Review the exact rules and historical data next.' if ready else 'Proposal saved with blocking issues. No backtest can run.')
        self.show_text('Saved strategy proposal: '+str(path)+'\n\nResearch review notes:\n'+candidate['review']['notes']+
                       '\n\nOriginal AI proposal (unverified):\n'+json.dumps(proposal,indent=2,ensure_ascii=False)+
                       ('\n\n'+describe_rules(json.dumps(proposal['rules'])) if ready else '')+
                       '\n\n'+result['notice'])

    def open_strategy_candidate(self):
        if self.busy: return
        paper=self.paper_path
        if paper is None: self.status.set('Choose the matching PDF first.'); return
        from research_bridge import DEFAULT_DIRECTORY
        name=filedialog.askopenfilename(title='Open saved strategy proposal',initialdir=str(DEFAULT_DIRECTORY),filetypes=[('Strategy proposal','*.json')])
        if not name: return
        self.proposals.pop(paper,None); self.proposal_handoffs.pop(paper,None)
        self.reviewed_candidates.pop(paper,None); self.candidate_paths.pop(paper,None)
        self._set_next(None,label='Checking the selected proposal…')
        def operation():
            from research_bridge import load_candidate
            return load_candidate(name,paper=paper)
        self._start('Checking the saved proposal and its source…',operation,lambda candidate:self._accept_candidate(paper,candidate,Path(name)))

    def review_backtest(self, _verified=None):
        if self.busy: return
        paper=self.paper_path
        proposal=self.proposals.get(paper)
        handoff=self.proposal_handoffs.get(paper)
        candidate=self.reviewed_candidates.get(paper)
        interpretation=self.structured_drafts.get(paper) if handoff is not None else None
        if handoff is not None:
            if interpretation is None or handoff.get('handoff',{}).get('bound_spec')!=interpretation or handoff.get('proposal')!=proposal:
                self.status.set('The interpretation changed. Generate the candidate again.'); return
            if _verified is None:
                def verify():
                    from interpretation_handoff import verify_handoff_proposal
                    if candidate is not None:
                        from research_bridge import verify_candidate
                        if verify_candidate(candidate)['proposal_result']!=handoff:
                            raise ValueError('The reviewed research and proposal differ. Reopen the saved proposal.')
                    return verify_handoff_proposal(handoff)
                def resume(checked):
                    if self.paper_path!=paper or self.proposal_handoffs.get(paper)!=checked:
                        raise ValueError('The candidate changed. Generate it again.')
                    self.review_backtest(_verified=checked)
                self._start('Checking the interpretation and candidate…',verify,resume)
                return
            if _verified!=handoff:
                self.status.set('The candidate changed. Generate it again.'); return
            paper_hash=interpretation['source_sha256']
            draft='Structured interpretation (unverified):\n'+json.dumps(interpretation['spec'],indent=2,ensure_ascii=False)
        else:
            draft=self.drafts.get(paper); paper_hash=self.draft_sources.get(paper)
            if paper is None or draft is None or paper_hash is None:
                self.status.set('Choose a paper and create its Ollama draft first.'); return
        if not isinstance(proposal,dict):
            self.status.set('Create a structured rule proposal with Ollama first.'); return
        if not proposal['supported'] or proposal['missing'] or not isinstance(proposal['rules'],dict):
            self.status.set('The AI reported unsupported or missing rules; this proposal cannot be backtested.')
            self.show_text('This proposal is incomplete or unsupported. Do not treat a backtest as a reproduction of this paper.\n\n'+json.dumps(proposal,indent=2,ensure_ascii=False)); return
        shell=tk.Toplevel(self.window); shell.title('Review historical backtest'); shell.geometry('820x760'); shell.minsize(760,580)
        canvas=tk.Canvas(shell,highlightthickness=0); scrollbar=ttk.Scrollbar(shell,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set); scrollbar.pack(side='right',fill='y'); canvas.pack(side='left',fill='both',expand=True)
        dialog=ttk.Frame(canvas); item=canvas.create_window((0,0),window=dialog,anchor='nw')
        dialog.bind('<Configure>',lambda _event:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda event:canvas.itemconfigure(item,width=event.width))
        ttk.Label(dialog,text='Only daily close/SMA features and explicit above/below long/flat rules are supported. Signals use completed closes; fills use the next available CSV row open, which might not be the next market session.',wraplength=770).pack(anchor='w',padx=14,pady=8)
        ttk.Label(dialog,text='Compare the editable proposal with the paper. If material paper rules are missing, do not run it as a reproduction.',wraplength=770).pack(anchor='w',padx=14)
        if interpretation is not None:
            claims=interpretation['spec']['claims']
            unknowns=[(i,claim) for i,claim in enumerate(claims,1) if claim['status']=='unknown']
            info_frame=ttk.Frame(dialog); info_frame.pack(fill='x',padx=14,pady=4)
            info=tk.Text(info_frame,wrap='word',height=5)
            info_scroll=ttk.Scrollbar(info_frame,orient='vertical',command=info.yview)
            info.configure(yscrollcommand=info_scroll.set); info_scroll.pack(side='right',fill='y'); info.pack(side='left',fill='x',expand=True)
            info.insert('1.0','UNVERIFIED INTERPRETATION — compare with the PDF. Claim numbers identify unknowns for your notes:\n'+'\n'.join(str(i)+': '+json.dumps(claim,ensure_ascii=False) for i,claim in enumerate(claims,1))); info.configure(state='disabled')
        else: unknowns=[]
        draft_frame=ttk.Frame(dialog); draft_frame.pack(fill='both',expand=True,padx=14,pady=5)
        rules_view=tk.Text(draft_frame,wrap='word',height=6); bar=ttk.Scrollbar(draft_frame,orient='vertical',command=rules_view.yview)
        rules_view.configure(yscrollcommand=bar.set); bar.pack(side='right',fill='y'); rules_view.pack(fill='both',expand=True)
        rules_view.insert('1.0',json.dumps(proposal['rules'],indent=2,ensure_ascii=False)); rules_view.edit_modified(False)
        ttk.Label(dialog,text='Plain-language view of the current rules (not proof of paper fidelity):').pack(anchor='w',padx=14)
        summary_frame=ttk.Frame(dialog); summary_frame.pack(fill='x',padx=14,pady=(0,4))
        rules_summary=tk.Text(summary_frame,wrap='word',height=3,state='disabled')
        summary_scroll=ttk.Scrollbar(summary_frame,orient='vertical',command=rules_summary.yview)
        rules_summary.configure(yscrollcommand=summary_scroll.set); summary_scroll.pack(side='right',fill='y'); rules_summary.pack(side='left',fill='x',expand=True)
        def refresh_summary():
            text=describe_rules(rules_view.get('1.0','end'))
            rules_summary.configure(state='normal'); rules_summary.delete('1.0','end'); rules_summary.insert('1.0',text); rules_summary.configure(state='disabled')
        refresh_summary()
        data={'path':None,'sha256':None}; data_label=tk.StringVar(value='No daily CSV selected')
        def choose_csv():
            if self.busy: return
            name=filedialog.askopenfilename(parent=shell,title='Choose daily OHLCV CSV',filetypes=[('CSV files','*.csv')])
            if not name: return
            path=Path(name)
            if path.suffix.lower()!='.csv' or not path.is_file():
                dialog_status.set('Choose an existing CSV file.'); return
            data['path']=None; data['sha256']=None; data_label.set('Checking CSV…'); confirmed.set(False)
            def fingerprint_csv():
                if path.stat().st_size>50_000_000: raise ValueError('CSV exceeds the 50 MB limit.')
                return file_sha256(path)
            def selected(digest):
                data['path']=path; data['sha256']=digest; data_label.set(str(path)); confirmed.set(False)
                dialog_status.set('CSV selected; its contents will be checked again before and after the backtest.')
            def failed(message):
                data_label.set('No daily CSV selected'); dialog_status.set(message)
            self._start('Checking the selected CSV…',fingerprint_csv,selected,on_error=failed)
        row=ttk.Frame(dialog); row.pack(fill='x',padx=14,pady=4)
        ttk.Button(row,text='Choose daily CSV',command=choose_csv).pack(side='left')
        ttk.Label(row,textvariable=data_label,wraplength=590).pack(side='left',padx=8)
        ttk.Label(dialog,text='Columns: date,open,high,low,close,volume. Calendar completeness, adjustments and corporate actions are not verified.',wraplength=770).pack(anchor='w',padx=14)
        form=ttk.Frame(dialog); form.pack(anchor='w',padx=14,pady=4)
        cash=tk.StringVar(); fee=tk.StringVar(); slip=tk.StringVar()
        for row,label,var in [(0,'Starting cash (USD)',cash),(1,'Fee (basis points)',fee),(2,'Slippage (basis points)',slip)]:
            ttk.Label(form,text=label).grid(row=row,column=0,sticky='w')
            ttk.Entry(form,textvariable=var,width=14).grid(row=row,column=1,padx=8,pady=2)
        ttk.Label(dialog,text='Explain how the rules relate to the paper, differences, and how each unknown affects this test (at least 40 characters):').pack(anchor='w',padx=14)
        notes=tk.Text(dialog,height=3,wrap='word'); notes.pack(fill='x',padx=14)
        unknowns_confirmed=tk.BooleanVar(value=False)
        if unknowns:
            ttk.Checkbutton(dialog,text='I reviewed the material unknowns and described their effects on this test in my notes.',variable=unknowns_confirmed).pack(anchor='w',padx=14)
        confirmed=tk.BooleanVar(value=False)
        ttk.Checkbutton(dialog,text='I checked the paper, rule, data and assumptions. This is only a historical simulation.',variable=confirmed).pack(anchor='w',padx=14,pady=4)
        reviewed={'signature':None}
        def signature():
            return (rules_view.get('1.0','end'),cash.get(),fee.get(),slip.get(),
                    notes.get('1.0','end'),str(data['path']),data['sha256'])
        def capture_confirmation(*_args):
            reviewed['signature']=signature() if confirmed.get() else None
        confirmed.trace_add('write',capture_confirmation)
        for variable in (cash,fee,slip,unknowns_confirmed): variable.trace_add('write',lambda *_args: confirmed.set(False))
        def edited(widget):
            def changed(_event):
                if widget.edit_modified():
                    confirmed.set(False); widget.edit_modified(False)
                    if widget is rules_view: refresh_summary()
            widget.bind('<<Modified>>',changed)
        edited(rules_view); edited(notes)
        dialog_status=tk.StringVar(value='')
        ttk.Label(dialog,textvariable=dialog_status,wraplength=770).pack(anchor='w',padx=14)
        def run():
            if self.busy: return
            try:
                if (self.paper_path!=paper or self.proposals.get(paper)!=proposal or self.proposal_handoffs.get(paper)!=handoff or
                    self.reviewed_candidates.get(paper)!=candidate or
                    (handoff is not None and self.structured_drafts.get(paper)!=interpretation) or
                    (handoff is None and (self.drafts.get(paper)!=draft or self.draft_sources.get(paper)!=paper_hash))):
                    raise ValueError('The selected paper or draft changed. Reopen the review.')
                if not confirmed.get(): raise ValueError('Confirm your paper, rule and data review first.')
                if reviewed['signature']!=signature(): raise ValueError('The rules, data or assumptions changed. Review and confirm again.')
                explanation=notes.get('1.0','end').strip()
                if len(explanation)<40: raise ValueError('Add at least 40 characters explaining the mapping and differences.')
                if unknowns and not unknowns_confirmed.get(): raise ValueError('Confirm that you reviewed the material unknowns and described their effects in your notes.')
                if data['path'] is None or data['sha256'] is None: raise ValueError('Choose a daily CSV first.')
                from backtest import validate_rules
                rules=validate_rules(parse_rules_json(rules_view.get('1.0','end')))
                initial=cash.get().strip(); fees=int(fee.get()); slippage=int(slip.get())
            except (ValueError,TypeError) as exc:
                dialog_status.set(str(exc)); return
            path=data['path']
            source_hash=data['sha256']
            reviewed_unknowns=not unknowns or unknowns_confirmed.get()
            controls=[]
            def disable(widget):
                for child in widget.winfo_children():
                    if isinstance(child,(ttk.Button,ttk.Entry,ttk.Checkbutton,tk.Text)):
                        controls.append((child,str(child.cget('state')))); child.configure(state='disabled')
                    disable(child)
            disable(dialog)
            def operation():
                if candidate is not None:
                    from research_bridge import run_candidate_backtest
                    return run_candidate_backtest(candidate,path,rules=rules,notes=explanation,
                        confirmed=True,unknowns_reviewed=reviewed_unknowns,
                        expected_csv_sha256=source_hash,starting_cash=initial,fee_bps=fees,slippage_bps=slippage)
                from backtest import run_backtest
                if file_sha256(paper)!=paper_hash: raise ValueError('The PDF changed since the AI draft. Read it again.')
                if handoff is not None:
                    from interpretation_handoff import verify_handoff_proposal
                    if verify_handoff_proposal(handoff)!=handoff: raise ValueError('The interpretation or candidate changed.')
                if file_sha256(path)!=source_hash: raise ValueError('The CSV changed since selection. Choose it and review again.')
                result=run_backtest(path,rules,starting_cash=initial,fee_bps=fees,slippage_bps=slippage)
                from backtest_analysis import analyze_backtest
                analysis=analyze_backtest(path,result,fee_bps=fees,slippage_bps=slippage)
                if file_sha256(path)!=source_hash or file_sha256(paper)!=paper_hash:
                    raise ValueError('The PDF or CSV changed during the backtest. The result was discarded.')
                return result,analysis
            def done(completed):
                if candidate is not None:
                    shell.destroy(); self._accept_backtest_record(paper,completed); return
                result,analysis=completed
                shell.destroy()
                self.show_backtest_result(result,paper,path,explanation,paper_hash,source_hash,draft,proposal,initial,fees,slippage,handoff=handoff,interpretation=interpretation,analysis=analysis)
            self._start('Running the historical simulation…',operation,done,on_error=dialog_status.set)
            def restore():
                if not dialog.winfo_exists(): return
                if self.busy: dialog.after(100,restore)
                else:
                    for widget,state in controls:
                        if widget.winfo_exists(): widget.configure(state=state)
            dialog.after(100,restore)
        ttk.Button(dialog,text='Run reviewed backtest',command=run).pack(pady=8)
        def close():
            if self.busy: dialog_status.set('Wait for the backtest to finish before closing.')
            else: shell.destroy()
        shell.protocol('WM_DELETE_WINDOW',close)

    def show_backtest_result(self, result, paper, data, notes, paper_hash, csv_hash, draft, proposal, initial, fees, slippage, *, handoff=None, interpretation=None, analysis=None):
        if result.get('csv_sha256')!=csv_hash:
            raise ValueError('The simulated data does not match the selected CSV.')
        record={'format_version':1,'kind':'historical_research_simulation',
                'created_at_utc':datetime.now(timezone.utc).isoformat(),
                'paper':{'path':str(paper.resolve()),'sha256':paper_hash},
                'csv':{'path':str(data.resolve()),'sha256':csv_hash},
                'ai_draft':draft,'ai_rule_proposal':proposal,'human_review_notes':notes,
                'assumptions':{'starting_cash_usd':initial,'fee_bps':fees,'slippage_bps':slippage},
                'simulation':result,
                'notice':'Research simulation only. AI interpretation and paper mapping are unverified. Not an approval to trade; no orders were sent.'}
        if analysis is not None:
            record['analysis']=analysis
        if handoff is not None:
            record['structured_interpretation']=interpretation
            record['interpretation_handoff']=handoff
        # Ensure the snapshot can be saved before presenting it as a complete result.
        snapshot=json.dumps(record,ensure_ascii=False,allow_nan=False)
        self._accept_backtest_record(paper,json.loads(snapshot))

    def _accept_backtest_record(self,paper,record):
        if self.paper_path!=paper: raise ValueError('The selected paper changed during the backtest.')
        self.backtest_results[paper]=record
        self.loaded_run=None; self.pipeline_run_path=None
        self.validation_report=None; self.validation_report_path=None
        self.view_backtest_result()
        self._set_next(None,label='Saving backtest for the next step…')
        path=ARTIFACT_DIRECTORY/('backtest-'+uuid4().hex+'.json')
        def operation():
            from research_bridge import save_json_new
            save_json_new(path,record)
            return path
        def done(saved):
            if self.paper_path!=paper or self.backtest_results.get(paper)!=record:
                raise ValueError('The selected backtest changed. Reopen the saved result.')
            self.pipeline_run_path=saved
            self._set_next('validation')
            self.status.set('Backtest saved locally. Next: review it and validate the fixed rules on separate later data.')
        self._start('Saving the reviewed backtest for validation…',operation,done)

    def open_saved_result(self):
        if self.busy: return
        name=filedialog.askopenfilename(title='Open saved historical result',filetypes=[('JSON files','*.json')])
        if not name: return
        self.loaded_run=None
        self.pipeline_run_path=None; self.validation_report=None; self.validation_report_path=None
        self._set_next(None,label='Checking the selected backtest…')
        def operation():
            from saved_run import load_run
            return load_run(name)
        def done(loaded):
            self.loaded_run=loaded
            self.pipeline_run_path=Path(loaded['run_path'])
            self.validation_report=None; self.validation_report_path=None
            self._set_next('validation',label='Next: Validate the opened backtest')
            self.display_backtest_result(loaded['record'])
            self.status.set('Saved result checked against its paper, data and simulation. No orders were placed.')
            scope=('This result also checks the saved reviewed-research/proposal/final-rule bindings; these hashes do not prove paper fidelity.' if 'reviewed_research_candidate' in loaded['record'] else 'This legacy result does not check saved interpretation text, AI proposal or review notes for changes.')
            self.show_text('Saved result: '+str(loaded['run_path'])+'\n\n'+loaded['notice']+'\n\nReopening checks PDF/CSV hashes and reproduces the simulation. '+scope+'\n\n'+self.details.get('1.0','end-1c'))
        self._start('Checking and reopening the saved result…',operation,done)

    def view_backtest_result(self):
        if self.busy: return
        record=self.backtest_results.get(self.paper_path)
        if record is None:
            self.status.set('Run a reviewed backtest for the selected paper first.'); return
        self.display_backtest_result(record)

    def display_backtest_result(self, record):
        result=record['simulation']; paper=record['paper']['path']; data=record['csv']['path']; notes=record['human_review_notes']
        lines=['Historical simulation; no broker orders were placed.',
               'Paper: '+str(paper),'Daily CSV: '+str(data),
               'Period: '+str(result['start_date'])+' to '+str(result['end_date']),
               'Starting cash: $'+str(result['starting_cash']),
               'Ending cash: $'+str(result['ending_cash']),
               'Ending marked equity: $'+str(result['ending_equity']),
               'Net profit / loss: $'+str(result['net_profit']),
               'Return: '+str(result['return_percent'])+'%',
               'Maximum closing-equity drawdown: '+str(result['max_drawdown_percent'])+'%',
               'Fills: '+str(len(result['fills']))+'; ending shares: '+str(result['ending_shares']),
               'Final target has no following CSV bar; this is not necessarily a new trade.' if result['unfilled_final_signal'] else 'No final target was generated.',
               'Rules actually simulated:\n'+json.dumps(result['rules'],indent=2,ensure_ascii=False),
               'Your mapping notes: '+notes, str(result['notice']),
               'CSV dates may have gaps. Adjustments and corporate actions are not verified; modeled fills and costs are illustrative. This does not prove paper reproduction or profitability. Paper trading requires separate approval: each manual order, or a bounded automatic session policy.']
        if record.get('analysis') is not None:
            from backtest_analysis import format_analysis
            lines.insert(1,format_analysis(record['analysis']))
        else:
            lines.insert(1,'This older result has no comparison report. Run a reviewed backtest again to add analysis.')
        self.status.set('Backtest and analysis complete; review the comparisons and limitations. No orders were placed.' if record.get('analysis') is not None else 'Historical simulation complete; no comparison report is stored. No orders were placed.')
        self.show_text('\n\n'.join(lines))

    def save_backtest_result(self):
        if self.busy: return
        record=self.backtest_results.get(self.paper_path)
        if record is None:
            self.status.set('Run a reviewed backtest for the selected paper first.'); return
        name=filedialog.asksaveasfilename(title='Save historical research result',defaultextension='.json',filetypes=[('JSON files','*.json')])
        if not name: return
        path=Path(name)
        if path.suffix.lower()!='.json':
            self.status.set('Choose a .json filename for the result.'); return
        try:
            with path.open('x',encoding='utf-8') as stream:
                json.dump(record,stream,indent=2,ensure_ascii=False,allow_nan=False)
        except FileExistsError:
            self.status.set('That file already exists. Choose a new filename; nothing was overwritten.'); return
        except (OSError,ValueError,TypeError):
            self.status.set('The result could not be fully saved. Check the location and try a new filename.'); return
        self.status.set('Historical research result saved: '+str(path))
        self.pipeline_run_path=path; self.loaded_run=None
        self._set_next('validation')

    def start_validation(self):
        if self.busy: return
        run=self.loaded_run
        name=run['run_path'] if run is not None else (str(self.pipeline_run_path) if self.pipeline_run_path is not None else filedialog.askopenfilename(title='Choose the saved original backtest',filetypes=[('JSON files','*.json')]))
        if not name: return
        def operation():
            from saved_run import load_run
            checked=load_run(name)
            if run is not None and checked['run_sha256']!=run['run_sha256']:
                raise ValueError('The opened backtest changed. Open and review it again.')
            return checked
        def done(checked):
            self.loaded_run=checked
            self.validation_report=None; self.validation_report_path=None
            self._set_next('validation')
            self.validation_dialog(checked)
        self._start('Checking the original backtest before validation…',operation,done)

    def validation_dialog(self,source):
        shell=tk.Toplevel(self.window); shell.title('Validate on later data'); shell.geometry('780x720')
        canvas=tk.Canvas(shell,highlightthickness=0)
        scrollbar=ttk.Scrollbar(shell,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set); scrollbar.pack(side='right',fill='y'); canvas.pack(side='left',fill='both',expand=True)
        dialog=ttk.Frame(canvas)
        item=canvas.create_window((0,0),window=dialog,anchor='nw')
        dialog.bind('<Configure>',lambda _event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda event: canvas.itemconfigure(item,width=event.width))
        ttk.Label(dialog,text='Freeze criteria, select a separate later CSV, then run the fixed rules. This does not approve or start paper trading.',wraplength=710).pack(anchor='w',padx=14,pady=10)
        ttk.Label(dialog,text='Original: '+source['run_path']+'\nLast original date: '+source['record']['simulation']['end_date'],wraplength=710).pack(anchor='w',padx=14)
        form=ttk.Frame(dialog); form.pack(anchor='w',padx=14,pady=8)
        symbol=tk.StringVar(); bars=tk.StringVar(value='60'); trips=tk.StringVar(value='5'); drawdown=tk.StringVar(value='20')
        entries=[]
        for row,(label,variable) in enumerate((('Instrument (user supplied)',symbol),('Minimum eligible bars after warm-up',bars),('Minimum completed round trips',trips),('Maximum closing drawdown (%)',drawdown))):
            ttk.Label(form,text=label).grid(row=row,column=0,sticky='w',pady=3)
            entry=ttk.Entry(form,textvariable=variable,width=24); entry.grid(row=row,column=1,padx=8); entries.append(entry)
        ttk.Label(dialog,text='Defaults are editable examples, not recommended trading limits. Positive net profit is also required in the base and higher-cost runs. The later run starts flat with cold indicators.',wraplength=710).pack(anchor='w',padx=14,pady=5)
        state={'plan':None,'path':None,'sha256':None}
        message=tk.StringVar(value='Set your criteria and freeze them before selecting later data.')
        data_label=tk.StringVar(value='No later CSV selected')
        def freeze():
            if self.busy: return
            try:
                inputs=(symbol.get().strip().upper(),int(bars.get()),int(trips.get()),drawdown.get().strip())
            except ValueError:
                message.set('Enter whole numbers for minimum bars and round trips.'); return
            freeze_button.configure(state='disabled')
            for entry in entries: entry.configure(state='disabled')
            def operation():
                from validation import create_plan
                plan=create_plan(source['run_path'],symbol=inputs[0],min_bars=inputs[1],min_roundtrips=inputs[2],max_drawdown=inputs[3])
                if plan['source_run_sha256']!=source['run_sha256']:
                    raise ValueError('The original backtest changed. Reopen it and review again.')
                return plan
            def done(plan):
                state['plan']=plan
                for entry in entries: entry.configure(state='disabled')
                choose_button.configure(state='normal')
                message.set('Criteria frozen. Choose a CSV whose dates are all after '+plan['original_end_date']+'.')
            def failed(text):
                freeze_button.configure(state='normal')
                for entry in entries: entry.configure(state='normal')
                message.set(text)
            self._start('Freezing reproduced rules and validation criteria…',operation,done,on_error=failed)
        freeze_button=ttk.Button(dialog,text='1. Freeze criteria',command=freeze); freeze_button.pack(anchor='w',padx=14,pady=6)
        def choose():
            if self.busy or state['plan'] is None: return
            name=filedialog.askopenfilename(parent=shell,title='Choose strictly later daily CSV',filetypes=[('CSV files','*.csv')])
            if not name: return
            path=Path(name); state['path']=None; state['sha256']=None; same.set(False); exposure.set('Unknown')
            choose_button.configure(state='disabled'); run_button.configure(state='disabled')
            def operation():
                if path.stat().st_size>50_000_000: raise ValueError('CSV exceeds the 50 MB limit.')
                return file_sha256(path)
            def done(digest):
                state['path']=path; state['sha256']=digest; data_label.set(str(path))
                choose_button.configure(state='normal'); run_button.configure(state='normal')
                message.set('Confirm data conventions and disclose prior exposure before running.')
            def failed(text):
                choose_button.configure(state='normal'); message.set(text)
            self._start('Checking the later CSV…',operation,done,on_error=failed)
        choose_button=ttk.Button(dialog,text='2. Choose later CSV',command=choose,state='disabled'); choose_button.pack(anchor='w',padx=14,pady=4)
        ttk.Label(dialog,textvariable=data_label,wraplength=710).pack(anchor='w',padx=14)
        same=tk.BooleanVar(value=False)
        same_box=ttk.Checkbutton(dialog,text='I checked that this CSV matches the original instrument, source and adjustment conventions.',variable=same)
        same_box.pack(anchor='w',padx=14,pady=8)
        ttk.Label(dialog,text='Have you already viewed or used this later data in research?',wraplength=710).pack(anchor='w',padx=14)
        exposure=tk.StringVar(value='Unknown')
        exposure_box=ttk.Combobox(dialog,textvariable=exposure,values=('Not previously seen','Already seen or used','Unknown'),state='readonly',width=30)
        exposure_box.pack(anchor='w',padx=14,pady=4)
        ttk.Label(dialog,text='This is your statement; SignalForge cannot verify it. Retesting or changing criteria after results are known can overfit.',wraplength=710).pack(anchor='w',padx=14,pady=4)
        def run():
            if self.busy: return
            if state['plan'] is None or state['path'] is None:
                message.set('Freeze criteria and choose a later CSV first.'); return
            if not same.get():
                message.set('Confirm the instrument and data conventions first.'); return
            mapping={'Not previously seen':'not_seen','Already seen or used':'already_seen','Unknown':'unknown'}
            prior=mapping.get(exposure.get(),'unknown')
            plan=json.loads(json.dumps(state['plan'])); path=state['path']; digest=state['sha256']
            for widget in (choose_button,run_button,same_box,exposure_box): widget.configure(state='disabled')
            def operation():
                from validation import evaluate_plan
                if file_sha256(path)!=digest: raise ValueError('The later CSV changed since selection. Choose it again.')
                report=evaluate_plan(plan,path,same_instrument_source=True,prior_exposure=prior)
                if report['later_data']['sha256']!=digest: raise ValueError('The later CSV changed. Select and review it again.')
                return report
            def done(report):
                shell.destroy()
                self._accept_validation_report(report)
            def failed(text):
                choose_button.configure(state='normal'); run_button.configure(state='normal'); same_box.configure(state='normal'); exposure_box.configure(state='readonly')
                message.set(text)
            self._start('Evaluating frozen rules on strictly later data…',operation,done,on_error=failed)
        run_button=ttk.Button(dialog,text='3. Run validation',command=run,state='disabled'); run_button.pack(anchor='w',padx=14,pady=8)
        ttk.Label(dialog,textvariable=message,wraplength=710).pack(anchor='w',padx=14,pady=4)
        def close():
            if self.busy: message.set('Wait for the current operation to finish before closing.')
            else: shell.destroy()
        shell.protocol('WM_DELETE_WINDOW',close)

    def _accept_validation_report(self,report,*,saved_path=None):
        self.validation_report=report
        self.validation_report_path=Path(saved_path) if saved_path is not None else None
        self.view_validation_report()
        if saved_path is not None:
            self._set_next('paper' if report['conditions_met'] is True else None,
                           label=None if report['conditions_met'] is True else 'Validation conditions not met')
            return
        self._set_next(None,label='Saving validation report…')
        path=ARTIFACT_DIRECTORY/('validation-'+uuid4().hex+'.json')
        def operation():
            from research_bridge import save_json_new
            save_json_new(path,report)
            return path
        def done(saved):
            if self.validation_report!=report: raise ValueError('The validation report changed.')
            self.validation_report_path=saved
            self._set_next('paper' if report['conditions_met'] is True else None,
                           label=None if report['conditions_met'] is True else 'Validation conditions not met')
            self.status.set('Validation saved. Next: review the paper session and its limits.' if report['conditions_met'] is True else 'Validation saved. Conditions were not met; the guided workflow stops here.')
        self._start('Saving the report for the paper-trading review…',operation,done)

    def view_validation_report(self):
        if self.busy: return
        if self.validation_report is None:
            self.status.set('Run validation or open a saved validation report first.'); return
        from validation import format_validation
        self.show_text(format_validation(self.validation_report))
        self.status.set('Validation report ready. Review its conditions; paper trading requires a separate confirmation.')

    def save_validation_report(self):
        if self.busy: return
        if self.validation_report is None:
            self.status.set('Run or open a validation report first.'); return
        name=filedialog.asksaveasfilename(title='Save validation report',defaultextension='.json',filetypes=[('JSON files','*.json')])
        if not name: return
        try:
            with Path(name).open('x',encoding='utf-8') as stream:
                json.dump(self.validation_report,stream,indent=2,ensure_ascii=False,allow_nan=False)
        except FileExistsError:
            self.status.set('That file exists. Choose a new filename.'); return
        except (OSError,ValueError,TypeError):
            self.status.set('The report could not be fully saved. Choose a new filename and try again.'); return
        self.status.set('Validation report saved: '+str(name))
        self.validation_report_path=Path(name)
        self._set_next('paper' if self.validation_report['conditions_met'] is True else None,
                       label=None if self.validation_report['conditions_met'] is True else 'Validation conditions not met')

    def open_validation_report(self):
        if self.busy: return
        name=filedialog.askopenfilename(title='Open saved validation report',filetypes=[('JSON files','*.json')])
        if not name: return
        self.validation_report=None
        self.validation_report_path=None
        self._set_next(None,label='Checking the selected validation report…')
        def operation():
            from validation import load_validation
            return load_validation(name)
        def done(report):
            self._accept_validation_report(report,saved_path=name)
        self._start('Reproducing the saved validation report and its inputs…',operation,done)

    def recover_paper_pilot(self):
        if self.busy: return
        key,secret=self.key.get(),self.secret.get()
        self.key.set(''); self.secret.set('')
        if not key or not secret:
            self.status.set('Enter paper credentials first. Recovery only stops/reconciles; it never submits.'); return
        def operation():
            from paper_broker import PaperBroker
            from paper_pilot import recover
            return recover(PaperBroker(key,secret))
        def done(value):
            self.show_text('Existing paper pilot stopped and reconciliation attempted. No order was submitted. Missing/partial outcomes remain blocked. Outstanding orders and holdings remain at the broker.\n\n'+json.dumps(value,indent=2,ensure_ascii=False))
            self.status.set('Paper recovery checked; no new intents enabled. No order was submitted.')
        self._start('Stopping and reconciling the existing account-bound paper journal…',operation,done)

    def paper_monitor_dialog(self, broker=None):
        if self.busy: return
        if broker is None:
            key,secret=self.key.get(),self.secret.get()
            self.key.set(''); self.secret.set('')
            if not key or not secret:
                self.status.set('Enter paper credentials to monitor an existing pilot. Monitoring never submits orders.'); return
        def operation():
            from paper_broker import PaperObserver
            from paper_monitor import connect
            observer=broker.observer() if broker is not None else PaperObserver(key,secret)
            return observer,connect(observer)
        def done(value): self.show_paper_monitor(*value)
        self._start('Opening the existing paper-session monitor…',operation,done)

    def show_paper_monitor(self, observer, session):
        from paper_monitor import NOTICE
        shell=tk.Toplevel(self.window); shell.title('Paper session monitor'); shell.geometry('850x720')
        panel=ttk.Frame(shell,padding=14); panel.pack(fill='both',expand=True)
        ttk.Label(panel,text='Paper session monitor',font=('Segoe UI',15,'bold')).pack(anchor='w')
        ttk.Label(panel,text='Reads broker account and order state; never submits or cancels orders. Risk issues or failed reads can stop NEW local intents. Pause/close stops watching only.',wraplength=800).pack(anchor='w',pady=6)
        ttk.Label(panel,text='Fixed session equity baseline: $'+session['baseline']+' · Account …'+session['account_id'][-8:],wraplength=800).pack(anchor='w')
        state={'watching':False,'refreshing':False,'exporting':False,'timer':None,'report':None,'closed':False}
        message=tk.StringVar(value='No background snapshots have been recorded yet.')
        ttk.Label(panel,textvariable=message,wraplength=800).pack(anchor='w',pady=5)
        row=ttk.Frame(panel); row.pack(anchor='w',pady=5)
        interval=tk.StringVar(value='60')
        ttk.Label(row,text='Refresh seconds').pack(side='left')
        ttk.Combobox(row,textvariable=interval,values=('30','60','300'),state='readonly',width=6).pack(side='left',padx=6)
        output_frame=ttk.Frame(panel); output_frame.pack(fill='both',expand=True,pady=6)
        output=tk.Text(output_frame,wrap='word',state='disabled')
        scrollbar=ttk.Scrollbar(output_frame,orient='vertical',command=output.yview)
        output.configure(yscrollcommand=scrollbar.set); scrollbar.pack(side='right',fill='y'); output.pack(side='left',fill='both',expand=True)
        output.configure(state='normal'); output.insert('1.0',NOTICE); output.configure(state='disabled')
        def cancel_timer():
            if state['timer'] is not None:
                try: shell.after_cancel(state['timer'])
                except tk.TclError: pass
                state['timer']=None
        def pause():
            state['watching']=False; cancel_timer()
            message.set('Watching paused. A running read may finish. The pilot, outstanding orders and positions are not canceled or stopped by Pause.')
        def schedule(delay=None):
            cancel_timer()
            if state['watching'] and not state['closed']:
                state['timer']=shell.after(delay if delay is not None else int(interval.get())*1000,refresh)
        def refresh():
            cancel_timer()
            if state['closed'] or state['refreshing'] or state['exporting']: return
            if self.busy:
                schedule(1000); message.set('Waiting for the current app operation before refreshing.'); return
            state['refreshing']=True
            message.set('Reading paper account/order state…')
            def operation():
                from paper_monitor import refresh
                return refresh(session,observer)
            def done(report):
                state['refreshing']=False; state['report']=report
                from paper_monitor import format_report
                output.configure(state='normal'); output.delete('1.0','end'); output.insert('1.0',format_report(report)); output.configure(state='disabled')
                latest=report['latest_observation']['payload']
                if not latest['refresh_ok']:
                    pause(); message.set('Refresh failed; automatic watching paused. Inspect the recorded issue and broker dashboard before retrying.')
                else:
                    message.set(('Watching automatically. ' if state['watching'] else 'Refresh complete; automatic watching is paused. ')+('Attention required; see the report.' if latest['issues'] else 'No issue detected in this non-atomic snapshot.'))
                    schedule()
            def failed(text):
                state['refreshing']=False; pause(); message.set(text+' Watching is paused; the last displayed account data is historical.')
            self._start('Refreshing the paper-session monitor…',operation,done,on_error=failed)
        def start():
            if state['closed'] or state['exporting']: return
            state['watching']=True
            if not state['refreshing']: refresh()
        ttk.Button(row,text='Start watching',command=start).pack(side='left',padx=4)
        ttk.Button(row,text='Pause watching',command=pause).pack(side='left',padx=4)
        ttk.Button(row,text='Refresh now',command=refresh).pack(side='left',padx=4)
        def export():
            if self.busy or state['refreshing'] or state['exporting']:
                message.set('Wait for the current operation to finish before exporting.'); return
            if state['report'] is None: message.set('Refresh the monitor before exporting.'); return
            pause()
            name=filedialog.asksaveasfilename(parent=shell,title='Export private paper monitor report',defaultextension='.json',initialfile='signalforge-paper-monitor.json',filetypes=[('JSON files','*.json')])
            if not name: return
            if Path(name).suffix.lower()!='.json': message.set('Choose a .json filename.'); return
            report=state['report']; state['exporting']=True
            def operation():
                with Path(name).open('x',encoding='utf-8') as stream:
                    json.dump(report,stream,indent=2,ensure_ascii=False,allow_nan=False)
            def done(_value): state['exporting']=False; message.set('Private report saved: '+str(name)+'. Watching remains paused.')
            def failed(_text): state['exporting']=False; message.set('Report could not be saved completely. Choose a new filename; existing files are not overwritten. Watching remains paused.')
            self._start('Exporting the private paper monitor report…',operation,done,on_error=failed)
        ttk.Button(panel,text='Export snapshot report',command=export).pack(anchor='w',pady=4)
        ttk.Label(panel,text='Export includes account identity, balances and recent order records. Store it privately. Account change and sampled drawdown are not verified strategy performance.',wraplength=800).pack(anchor='w',pady=4)
        def close():
            pause()
            if state['refreshing'] or state['exporting']:
                message.set('Watching paused. Wait for the running read/export to finish before closing.'); return
            state['closed']=True; shell.destroy()
        shell.protocol('WM_DELETE_WINDOW',close)
        refresh()

    def paper_pilot_dialog(self,*,report_path=None):
        if self.busy: return
        name=str(report_path) if report_path is not None else filedialog.askopenfilename(title='Choose a saved validation report whose conditions were met',filetypes=[('JSON files','*.json')])
        if not name: return
        from paper_pilot import NOTICE
        shell=tk.Toplevel(self.window); shell.title('Paper trading session'); shell.geometry('800x780')
        canvas=tk.Canvas(shell,highlightthickness=0); scrollbar=ttk.Scrollbar(shell,orient='vertical',command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set); scrollbar.pack(side='right',fill='y'); canvas.pack(side='left',fill='both',expand=True)
        panel=ttk.Frame(canvas,padding=14); item=canvas.create_window((0,0),window=panel,anchor='nw')
        panel.bind('<Configure>',lambda _event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda event: canvas.itemconfigure(item,width=event.width))
        ttk.Label(panel,text='Review and run a paper trading session',font=('Segoe UI',13,'bold')).pack(anchor='w')
        ttk.Label(panel,text='Validation: '+str(name),wraplength=730).pack(anchor='w',pady=5)
        ttk.Label(panel,text='Enter paper credentials in the main window, set explicit limits, and connect. Use the same validated instrument and matching IEX/raw data conventions. No order is sent by Connect or Start.',wraplength=730).pack(anchor='w',pady=5)
        state={'session':None,'broker':None,'prepared':None,'runner':None,'timer':None,'closed':False,'auto_busy':False}
        form=ttk.Frame(panel); form.pack(anchor='w',pady=5)
        variables={}; entries=[]
        for row,(field,label,default) in enumerate((('max_position_shares','Maximum position (whole shares)','1'),('max_order_shares','Maximum order (whole shares)','1'),('max_order_notional','Maximum limit-price notional (USD)',''),('max_session_loss','Maximum loss since session creation (USD)',''))):
            variable=tk.StringVar(value=default); variables[field]=variable
            ttk.Label(form,text=label).grid(row=row,column=0,sticky='w',pady=3)
            entry=ttk.Entry(form,textvariable=variable,width=20); entry.grid(row=row,column=1,padx=8); entries.append(entry)
        acknowledged=tk.BooleanVar(value=False)
        acknowledgement_box=ttk.Checkbutton(panel,text='I reviewed the validation, checked the symbol/data match, and will use a dedicated paper account without other trading.',variable=acknowledged)
        acknowledgement_box.pack(anchor='w',pady=5)
        ttk.Label(panel,text=NOTICE,wraplength=730).pack(anchor='w',pady=5)
        message=tk.StringVar(value='Set your limits. These remain fixed for this account pilot; its original loss baseline cannot be reset by restarting.')
        ttk.Label(panel,textvariable=message,wraplength=730).pack(anchor='w',pady=5)
        output=tk.Text(panel,height=7,wrap='word',state='disabled'); output.pack(fill='x',pady=5)
        def show(text):
            output.configure(state='normal'); output.delete('1.0','end'); output.insert('1.0',text); output.configure(state='disabled')
        def show_state(value):
            snapshot=value.get('journal',value)
            session=snapshot.get('session',{})
            show(json.dumps({'stopped':session.get('stopped'),'fixed_session_baseline':session.get('baseline'),'frozen_limits':session.get('limits'),'intents':snapshot.get('intents',[]),'outcome':value.get('outcome'),'broker_status':value.get('broker_status')},indent=2,ensure_ascii=False)+'\n\n'+value.get('notice','Accepted is not a fill. Use Reconcile to refresh broker order and position state.'))
        def connect():
            if self.busy: return
            if not acknowledged.get(): message.set('Confirm the validation, symbol, data conventions and dedicated account first.'); return
            key,secret=self.key.get(),self.secret.get()
            if not key or not secret: message.set('Enter paper credentials in the main window first.'); return
            try:
                limits={field:(int(variable.get()) if field.endswith('_shares') else variable.get().strip()) for field,variable in variables.items()}
            except ValueError:
                message.set('Share limits must be whole numbers.'); return
            self.key.set(''); self.secret.set('')
            for entry in entries: entry.configure(state='disabled')
            acknowledgement_box.configure(state='disabled')
            connect_button.configure(state='disabled')
            def operation():
                from paper_broker import PaperBroker
                from paper_pilot import connect
                broker=PaperBroker(key,secret)
                return broker,connect(name,broker,limits)
            def done(value):
                state['broker'],state['session']=value
                from paper_pilot import status
                show_state(status(state['session']))
                for button in (start_button,prepare_button,reconcile_button,stop_button,monitor_button,auto_button): button.configure(state='normal')
                message.set('Connected, stopped. Choose a bounded automated session below, or prepare manual orders.')
            def failed(text):
                for entry in entries: entry.configure(state='normal')
                acknowledgement_box.configure(state='normal')
                connect_button.configure(state='normal'); message.set(text+' Re-enter credentials to retry.')
            self._start('Connecting the validated paper pilot…',operation,done,on_error=failed)
        connect_button=ttk.Button(panel,text='Connect / resume paper pilot',command=connect); connect_button.pack(anchor='w',pady=5)
        row=ttk.Frame(panel); row.pack(anchor='w',pady=5)
        def start():
            if self.busy or state['session'] is None: return
            def operation():
                from paper_pilot import start
                return start(state['session'],state['broker'])
            def done(value): show_state(value); message.set('Paper session started. Prepare a concrete limit order for review. No order has been sent by Start.')
            self._start('Checking account and starting the paper session…',operation,done,on_error=message.set)
        start_button=ttk.Button(row,text='Start session',command=start,state='disabled'); start_button.pack(side='left')
        def reconcile():
            if self.busy or state['session'] is None: return
            state['prepared']=None; confirmed.set(False)
            def operation():
                from paper_pilot import reconcile
                return reconcile(state['session'],state['broker'])
            def done(value): show_state(value); message.set('Reconciliation checked. Unknown, pending or partial intents remain blocked. Missing lookup never permits a retry.')
            self._start('Reconciling paper orders and broker positions…',operation,done,on_error=message.set)
        reconcile_button=ttk.Button(row,text='Reconcile orders',command=reconcile,state='disabled'); reconcile_button.pack(side='left',padx=8)
        def stop():
            cancel_timer()
            if state['session'] is None: return True
            try:
                from paper_pilot import stop
                if state['runner'] is not None:
                    stopped=state['runner'].stop()
                    if stopped.get('stop_confirmed') is not True:
                        set_automatic_controls(True)
                        raise ValueError('Local automatic stop could not be confirmed.')
                value=stop(state['session']); state['prepared']=None; confirmed.set(False); show_state(value)
                if not state['auto_busy']: set_automatic_controls(False)
                message.set('Stopped new intents. An in-flight order may still submit or fill. Outstanding orders and positions remain; manage them in the Alpaca paper dashboard.')
                return True
            except Exception:
                message.set('Could not confirm the local stop. Check the Alpaca paper dashboard and retry stopping.')
                return False
        stop_button=ttk.Button(row,text='Stop new intents',command=stop,state='disabled'); stop_button.pack(side='left')
        monitor_button=ttk.Button(row,text='Monitor',command=lambda:self.paper_monitor_dialog(broker=state['broker']),state='disabled'); monitor_button.pack(side='left',padx=8)
        auto_panel=ttk.LabelFrame(panel,text='Automated paper session — optional',padding=8); auto_panel.pack(fill='x',pady=8)
        order_form=ttk.Frame(panel); order_form.pack(anchor='w',pady=5)
        quantity=tk.StringVar(value='1'); price=tk.StringVar()
        for column,(label,variable) in enumerate((('Whole-share quantity',quantity),('Limit price (USD, at least $1)',price))):
            ttk.Label(order_form,text=label).grid(row=0,column=column,padx=(0,12),sticky='w')
            ttk.Entry(order_form,textvariable=variable,width=22).grid(row=1,column=column,padx=(0,12),sticky='w')
        confirmed=tk.BooleanVar(value=False)
        def invalidate(*_args): state['prepared']=None; confirmed.set(False)
        quantity.trace_add('write',invalidate); price.trace_add('write',invalidate)
        def prepare():
            if self.busy or state['session'] is None: return
            invalidate()
            try: qty=int(quantity.get())
            except ValueError: message.set('Enter a whole-share quantity.'); return
            limit=price.get().strip()
            def operation():
                from paper_pilot import prepare
                return prepare(state['session'],state['broker'],quantity=qty,limit_price=limit)
            def done(value):
                if quantity.get().strip()!=str(qty) or price.get().strip()!=limit:
                    message.set('Inputs changed while preparing. Prepare and review again.'); return
                state['prepared']=value
                confirmed.set(False)
                order=value['order']
                show('NOT SUBMITTED — REVIEW THIS PAPER ORDER\n'+json.dumps(order,indent=2)+'\n\nIEX quote: '+json.dumps(value['quote'])+'\n\nDay limit order; not extended hours. It may remain unfilled. This review expires after 60 seconds; state is refreshed again before dispatch.')
                message.set('Review the side, instrument, quantity, limit and signal date, then explicitly confirm below.')
            self._start('Preparing the fixed paper decision with fresh account state…',operation,done,on_error=message.set)
        prepare_button=ttk.Button(panel,text='Prepare paper limit order',command=prepare,state='disabled'); prepare_button.pack(anchor='w',pady=5)
        ttk.Checkbutton(panel,text='I approve exactly the displayed PAPER symbol, side, quantity and limit price. Submit once.',variable=confirmed).pack(anchor='w',pady=5)
        def submit():
            if self.busy: return
            if state['prepared'] is None or not confirmed.get(): message.set('Prepare and explicitly confirm the displayed concrete paper order first.'); return
            reviewed=json.loads(json.dumps(state['prepared'])); state['prepared']=None; confirmed.set(False)
            def operation():
                from paper_pilot import dispatch
                return dispatch(reviewed,state['broker'],confirmed=True)
            def done(value):
                show_state(value)
                message.set('No POST was attempted; the committed intent remains blocked for manual investigation.' if value['outcome']=='not_submitted' else 'One paper submission attempt recorded. Broker acceptance is not a fill. Reconcile before any further order; never retry an unknown outcome.')
            self._start('Refreshing and submitting ONE confirmed paper limit order…',operation,done,on_error=message.set)
        submit_button=ttk.Button(panel,text='Submit confirmed PAPER order once',command=submit); submit_button.pack(anchor='w',pady=5)
        auto_fields={}; auto_entries=[]
        for row,(field,label,default) in enumerate((
            ('entry_shares','Shares per entry','1'),
            ('interval_seconds','Check interval (seconds, 30–300)','60'),
            ('duration_minutes','Stop after (minutes, 1–390)','30'),
            ('max_orders','Maximum submission attempts (1–20)','1'),
            ('max_spread_bps','Maximum quote spread (basis points, 0–100)','10'))):
            variable=tk.StringVar(value=default); auto_fields[field]=variable
            ttk.Label(auto_panel,text=label).grid(row=row,column=0,sticky='w',pady=2)
            entry=ttk.Entry(auto_panel,textvariable=variable,width=12); entry.grid(row=row,column=1,sticky='w',padx=8); auto_entries.append(entry)
        auto_approved=tk.BooleanVar(value=False)
        auto_check=ttk.Checkbutton(auto_panel,text='I authorize automatic PAPER orders within the reviewed session policy.',variable=auto_approved)
        auto_check.grid(row=5,column=0,columnspan=2,sticky='w',pady=5)
        ttk.Label(auto_panel,text='Completed daily signals only. Entries use the ask rounded down to cents; full exits use the bid rounded up. No order retries. Stop/expiry does not cancel orders or sell holdings. Keep this app open; restart requires new approval.',wraplength=700).grid(row=6,column=0,columnspan=2,sticky='w',pady=4)
        for variable in auto_fields.values(): variable.trace_add('write',lambda *_:auto_approved.set(False))
        def cancel_timer():
            if state['timer'] is not None:
                shell.after_cancel(state['timer']); state['timer']=None
        def set_automatic_controls(active):
            for button in (start_button,prepare_button,reconcile_button,submit_button): button.configure(state='disabled' if active else 'normal')
            auto_button.configure(state='disabled' if active or state['session'] is None else 'normal')
            for entry in auto_entries: entry.configure(state='disabled' if active else 'normal')
            auto_check.configure(state='disabled' if active else 'normal')
            if not active: auto_approved.set(False)
        def automatic_failed(_text):
            state['auto_busy']=False
            if stop():
                message.set('Automatic paper session stopped after an error. Check the journal and reconcile in the paper dashboard before approving another session.')
        def automatic_start_failed(_text):
            state['auto_busy']=False
            cancel_timer()
            outcome=state['runner'].status()
            show(json.dumps(outcome,indent=2,ensure_ascii=False))
            stopped=outcome.get('stop_confirmed')
            if stopped is None:
                # No execution ownership was acquired. Never stop another owner
                # merely because this dialog failed to start its own runner.
                state['runner']=None
                set_automatic_controls(False)
                message.set('Automatic session did not start. Another session may own this account; its state was not changed. Inspect the running session before trying again.')
            elif stopped is False:
                set_automatic_controls(True)
                message.set('Automatic session could not start and its local stop is unconfirmed. Use Stop and check the paper dashboard before proceeding.')
            else:
                set_automatic_controls(False)
                message.set('Automatic session could not start. Its local stop was confirmed; review account state and settings before approving a new session.')
        def automatic_done(value):
            state['auto_busy']=False
            runner=state['runner']
            from paper_automation import format_status
            show(format_status(value))
            message.set(value.get('message','Paper session checked.'))
            if runner is not None and runner.active:
                state['timer']=shell.after(state['interval']*1000,automatic_tick)
            else:
                set_automatic_controls(value.get('stop_confirmed') is False)
        def automatic_tick():
            state['timer']=None
            runner=state['runner']
            if state['closed'] or runner is None or not runner.active: return
            if self.busy:
                state['timer']=shell.after(1000,automatic_tick); return
            state['auto_busy']=True
            self._start('Checking the approved automated PAPER session…',runner.tick,automatic_done,on_error=automatic_failed)
        def start_automatic():
            if self.busy or state['session'] is None: return
            if not auto_approved.get(): message.set('Review the session policy and explicitly authorize automatic PAPER orders first.'); return
            try:
                policy={field:(variable.get().strip() if field=='max_spread_bps' else int(variable.get())) for field,variable in auto_fields.items()}
                from paper_automation import AutomatedSession
                from paper_pilot import status
                runner=AutomatedSession(state['session'],state['broker'],policy)
                frozen=status(state['session'])['session']
            except (ValueError,TypeError): message.set('Check all automation fields and the saved paper session.'); return
            summary=('Allow AUTOMATIC PAPER orders for '+state['session']['symbol']+'?\n\nValidation: '+str(name)+
                     '\nValidation digest: '+state['session']['validation_sha256']+
                     '\nFrozen account limits: '+json.dumps(frozen['limits'])+
                     '\nFixed loss baseline: '+str(frozen['baseline'])+
                     '\nSession policy: '+json.dumps(policy)+
                     '\n\nCompleted daily signals; fixed entry shares and full exits. Buy at ask rounded down / sell at bid rounded up to cents. Day limit orders can remain unfilled. These are not backtest next-open fills.'+
                     '\n\nApproval allows submission without confirming each order. No automatic restart. Stop does not cancel orders or close positions.')
            if not messagebox.askyesno('Approve bounded PAPER automation',summary,parent=shell,default='no'): return
            invalidate(); state['runner']=runner; state['interval']=policy['interval_seconds']; state['auto_busy']=True
            set_automatic_controls(True)
            def started(value):
                automatic_done(value)
                cancel_timer()
                if runner.active: state['timer']=shell.after(0,automatic_tick)
            self._start('Starting the explicitly approved PAPER session…',lambda:runner.start(confirmed=True),started,on_error=automatic_start_failed)
        auto_button=ttk.Button(auto_panel,text='Review and start automatic PAPER session',command=start_automatic,state='disabled')
        auto_button.grid(row=7,column=0,columnspan=2,sticky='w',pady=5)
        self.paper_stop_hooks.append(stop)
        def close():
            if not stop(): return
            if self.busy: message.set('Stop requested. Wait for the operation to finish before closing. An in-flight order may still submit or fill.'); return
            state['closed']=True; state['broker']=None; state['prepared']=None; state['runner']=None
            self.paper_stop_hooks.remove(stop)
            shell.destroy()
        shell.protocol('WM_DELETE_WINDOW',close)

    def preview_saved_strategy(self):
        if self.busy: return
        if self.loaded_run is None:
            self.status.set('Open a saved result first.'); return
        run=self.loaded_run
        dialog=tk.Toplevel(self.window); dialog.title('Read-only paper preview'); dialog.geometry('700x570')
        ttk.Label(dialog,text='Preview uses the opened saved result and completed IEX daily bars. No order is sent and these limits are not enforced.',wraplength=660).pack(anchor='w',padx=14,pady=10)
        ttk.Label(dialog,text='Saved result: '+str(run['run_path']),wraplength=660).pack(anchor='w',padx=14)
        ttk.Label(dialog,text='Enter the symbol yourself: the saved CSV does not prove which symbol it contains. Enter your paper-account equity at the start of today; that baseline is not verified.',wraplength=660).pack(anchor='w',padx=14,pady=8)
        form=ttk.Frame(dialog); form.pack(anchor='w',padx=14)
        variables={}
        for row,(name,label) in enumerate((('symbol','Symbol'),('quantity','Preview quantity (shares)'),('max_position','Maximum position (shares)'),('max_order','Maximum order (shares)'),('max_loss','Maximum daily loss ($)'),('baseline','Today’s starting equity ($)'))):
            variables[name]=tk.StringVar()
            ttk.Label(form,text=label).grid(row=row,column=0,sticky='w',pady=3)
            ttk.Entry(form,textvariable=variables[name],width=28).grid(row=row,column=1,padx=8,pady=3)
        confirmed=tk.BooleanVar(value=False)
        variables['symbol'].trace_add('write',lambda *_: confirmed.set(False))
        confirm_box=ttk.Checkbutton(dialog,text='I checked that this symbol matches the saved research and data.',variable=confirmed)
        confirm_box.pack(anchor='w',padx=14,pady=8)
        message=tk.StringVar(value='Enter paper credentials in the main window. The most recent completed close is not a live quote.')
        ttk.Label(dialog,textvariable=message,wraplength=660).pack(anchor='w',padx=14,pady=4)
        def run_preview():
            if self.busy: return
            if not confirmed.get(): message.set('Confirm the symbol matches your research and saved data.'); return
            if self.loaded_run is not run: message.set('The saved result changed. Reopen this preview.'); return
            key,secret=self.key.get(),self.secret.get()
            if not key or not secret: message.set('Enter your paper credentials in the main window first.'); return
            inputs={name:value.get().strip() for name,value in variables.items()}
            try:
                quantity=int(inputs['quantity']); max_position=int(inputs['max_position']); max_order=int(inputs['max_order'])
            except ValueError:
                message.set('Enter whole numbers for quantity and share limits.'); return
            symbol=inputs['symbol'].upper()
            if not symbol or not inputs['baseline'] or not inputs['max_loss']:
                message.set('Complete all fields.'); return
            self.key.set(''); self.secret.set('')
            run_button.configure(state='disabled'); confirm_box.configure(state='disabled')
            for child in form.winfo_children():
                if isinstance(child,ttk.Entry): child.configure(state='disabled')
            def operation():
                from paper_market_data import collect
                from paper_connection import check_account
                from paper_preview import preview_saved_run
                market=collect(key,secret,symbol=symbol,start_date=(datetime.now(timezone.utc).date()-timedelta(days=729)).isoformat())
                observed_at=datetime.now(timezone.utc).isoformat()
                account=check_account(key,secret)
                account['observed_at']=observed_at
                return preview_saved_run(run['run_path'],market,account,{'max_position_shares':max_position,'max_order_shares':max_order,'max_daily_loss':inputs['max_loss']},quantity=quantity,baseline_equity=inputs['baseline'],now=datetime.now(timezone.utc).isoformat())
            def done(result):
                if self.loaded_run is not run or result['run_sha256']!=run['run_sha256']:
                    raise ValueError('The selected result changed; reopen it and try again.')
                self.status.set('Read-only paper preview complete. No orders were placed.')
                self.show_text('Read-only paper preview; no orders placed.\n\nSaved result: '+str(run['run_path'])+'\nSymbol: '+result['symbol']+' (user supplied)\nCompleted session: '+result['session']+'\nRule target: '+result['target']+'\nCurrent shares: '+str(result['current_shares'])+'\nIllustrative action: '+result['preview_side']+' '+str(result['preview_quantity'])+' shares\nHistorical close: $'+result['reference_close']+'\nEstimated value at that close: $'+result['estimated_notional']+'\nStated daily loss: $'+result['stated_daily_loss']+'\nUser-entered starting equity: $'+inputs['baseline']+'; daily loss limit: $'+inputs['max_loss']+'; maximum position: '+str(max_position)+' shares; maximum order: '+str(max_order)+' shares.\nIndicative checks only: '+('no issues found' if result['checks_passed'] else 'issues found')+'\n'+('\n'.join(result['reasons']))+'\n\n'+result['notice'])
                dialog.destroy()
            def failed(error):
                run_button.configure(state='normal'); confirm_box.configure(state='normal')
                for child in form.winfo_children():
                    if isinstance(child,ttk.Entry): child.configure(state='normal')
                message.set(error+' Re-enter your paper credentials to retry.')
            self._start('Checking saved rules and gathering paper data…',operation,done,on_error=failed)
        run_button=ttk.Button(dialog,text='Run read-only preview',command=run_preview)
        run_button.pack(anchor='w',padx=14,pady=8)
        def close_dialog():
            if self.busy: message.set('Wait for the preview to finish before closing.')
            else: dialog.destroy()
        dialog.protocol('WM_DELETE_WINDOW',close_dialog)

    def check_paper_account(self):
        if self.busy: return
        key=self.key.get(); secret=self.secret.get()
        if not key or not secret:
            self.status.set('Enter your Alpaca paper key and secret.'); return
        self.key.set(''); self.secret.set('')
        def operation():
            from paper_connection import check_account
            try: return check_account(key,secret)
            except ValueError as exc:
                message=str(exc).replace(key,'[redacted]').replace(secret,'[redacted]')
                raise ValueError(message) from None
        self._start('Checking the Alpaca paper account…',operation,self.show_paper_account)

    def show_paper_account(self, report):
        if not isinstance(report,dict) or type(report.get('trading_blocked')) is not bool:
            raise ValueError('Invalid account response.')
        positions=report['positions']
        if not isinstance(positions,list): raise ValueError('Invalid account response.')
        lines=['Alpaca paper-account connection check; no orders were placed.',
               'Account status: '+str(report['status']),'Equity: '+str(report['equity']),
               'Cash: '+str(report['cash']),'Buying power: '+str(report['buying_power']),
               'Trading blocked: '+('Yes' if report['trading_blocked'] else 'No'),
               'Open paper orders: '+str(report['open_order_count']),'Paper positions:']
        if positions:
            lines.extend(str(item['symbol'])+': '+str(item['quantity'])+' units; market value '+str(item['market_value']) for item in positions)
        else: lines.append('None')
        lines.append('This check places no orders. Paper sessions require separate explicit approval; live trading is unavailable.')
        self.status.set('Paper account checked. No orders were placed.')
        self.show_text('\n'.join(lines))


def main():
    window=tk.Tk()
    ResearchApp(window)
    window.mainloop()


if __name__=='__main__': main()
