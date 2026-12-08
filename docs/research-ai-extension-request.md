# SignalForge - Agent Orchestration, Retrieval and LLM Evaluation

Extend the existing SignalForge platform with production-oriented agent orchestration, retrieval-augmented generation, LLM observability, and systematic evaluation.

Before implementing anything, inspect the existing repository, architecture, strategy schemas, extraction pipeline, simulation engine, and automated tests. Reuse existing components and avoid unnecessary architectural rewrites.

Preserve the project's fundamental separation between probabilistic AI interpretation and deterministic strategy validation, simulation, risk management, and execution.

## 1. LangGraph Agent Orchestration

Integrate LangGraph into the existing research interpretation pipeline.

Implement a structured workflow covering:

- Research-paper ingestion
- Document parsing
- Relevant passage retrieval
- Hypothesis extraction
- Trading-rule extraction
- Strategy specification mapping
- Pydantic schema validation
- Research-claim verification
- Deterministic preflight checks
- Human review and approval

Implement explicit workflow state, conditional transitions, bounded retries, error handling, and appropriate stopping conditions.

Invalid or incomplete strategy specifications must not advance automatically into simulation or execution.

Avoid introducing unnecessary autonomous agents. Prefer controlled, reproducible workflows with clear responsibilities.

## 2. Retrieval-Augmented Generation and Vector Retrieval

Implement a research-paper knowledge base that supports retrieval of relevant source passages.

Include:

- PDF text extraction and document chunking
- Document metadata and page references
- Embedding generation
- Persistent vector indexing
- Semantic similarity retrieval
- Source attribution
- Retrieval of supporting evidence for extracted hypotheses
- Verification of generated strategy rules against source passages
- Detection and rejection of unsupported claims

Evaluate lightweight, locally compatible vector storage options and choose one appropriate for the existing architecture.

Prefer locally hosted embedding models where practical. Preserve compatibility with Ollama and my existing hardware.

Do not replace deterministic validation with LLM-based verification.

## 3. Langfuse Observability

Integrate Langfuse into the LLM research pipeline.

Track:

- LLM requests and responses
- Model identifiers
- Prompt versions
- Workflow stages
- Retrieval operations
- Response latency
- Token usage where available
- Extraction failures
- Schema validation failures
- Retry attempts
- Unsupported research claims
- Evaluation results

Ensure traces can be associated with individual research experiments.

Avoid exposing credentials, sensitive documents, or financial account information through telemetry.

Observability failures must not compromise the deterministic simulation or risk-management systems.

## 4. LLM Evaluation Framework

Develop a reproducible evaluation suite using labelled research passages with manually established expected outputs.

Measure:

- Hypothesis extraction accuracy
- Trading-rule extraction accuracy
- Strategy schema compliance
- Source attribution accuracy
- Unsupported claim frequency
- Retrieval relevance
- Response latency
- Invalid-output rejection rate
- Workflow completion and failure rates

Include positive, negative, ambiguous, malformed, and adversarial test cases.

Test cases should include missing strategy parameters, contradictory research claims, invalid JSON, unsupported assumptions, and prompt injection embedded within research documents.

Separate deterministic regression tests from stochastic LLM quality evaluations.

Document how each metric is calculated and avoid claiming accuracy improvements without measured evidence.

## 5. Integration and Verification

Use the existing project agents where appropriate, especially the reviewer, mapping, strategy preflight, simulation, platform feature, and credit-monitoring agents.

Requirements:

- Preserve existing functionality.
- Maintain backwards compatibility where practical.
- Use typed interfaces and validated schemas.
- Add automated unit and integration tests.
- Run the existing regression test suite.
- Document architectural decisions.
- Provide reproducible evaluation commands.
- Update the GitHub README.
- Record actual benchmarks and evaluation results.
- Clearly distinguish implemented functionality from future work.

Do not implement live trading or broker execution as part of this task.

## 6. Credit Efficiency

Reuse existing modules rather than rewriting functioning components.

Use deterministic scripts and existing test infrastructure for repetitive tasks.

Where appropriate, use the existing local Ollama integration for non-sensitive development and evaluation tasks.

Maintain persistent checkpoints and an implementation progress log.

Prioritize working functionality, reliability, and measurable results over interface changes or unnecessary architectural complexity.

## 7. Final Deliverables

Provide:

- Implemented features
- Updated architecture documentation
- Automated test results
- Evaluation dataset and methodology
- Measured performance and quality metrics
- Remaining limitations
- Exact reproduction instructions
- Updated résumé bullets based exclusively on completed, verified functionality

The final résumé bullets must not describe planned features as completed accomplishments.