# English manuscript style

## Voice and sentence structure

Name the object, action, and consequence. Use the [writing guides](../methods/index.md) where helpful. Let the research question determine which properties matter.

When the venue permits first person, use **we** to identify what the authors propose, define, prove, or evaluate. Use the method or technical object as the subject when explaining its behavior. The present tense usually fits definitions and algorithm behavior. The past tense often fits completed experiments. Use passive voice when the affected object is the topic.

A compound sentence can connect a condition to an operation. Split it when several independent claims compete for attention. A shorter sentence can then explain a consequence or restriction.

Keep each paragraph centered on one technical point. For a method, explain the proposed operation and illustrate its consequence. For an experiment, give the setting and observed result before its interpretation.

Follow the [shared prose guidance](../MODULE.md) and venue conventions for punctuation, headings and numbering. Embed results in complete sentences that identify the metric, population and comparator.

## Vocabulary and precision

Choose verbs by the contribution actually established. **Define** specifies meaning. **Formulate** states a problem or objective. **Compute**, **partition**, or **update** explains an operation. **Prove** and **derive** call for mathematical support. **Observe** and **report** introduce empirical findings. Use **may** for a plausible explanation that remains untested.

Connectives such as **however**, **therefore**, and **for example** should express an actual logical relation. Use them where the reader needs help following a contrast, an inference, or an illustration.

Use a measurable object with a comparative verb. A system can reduce query latency or increase throughput. Words such as **efficient**, **robust**, **optimal**, and **significant** need a clear standard. Distinguish statistical significance from the size of an observed effect.

Keep technical names stable. Accuracy, precision, recall, and the F1 score denote different metrics. Define the metric and preserve its spelling across text, tables, and axes.

Check the [terminology list](terminology-banlist.md) for required changes, context-dependent terms and optional wording preferences. Keep technical meanings intact. Follow the [writing module](../MODULE.md) for delivery checks.

## Title and abstract

When a method already has an established name, the title can pair it with the task and central mechanism. Otherwise, use the task or finding directly.

A typical abstract moves from the task and existing limitation to the proposed approach and strongest supported result. Adapt the structure to the venue and type of contribution. Mention a complexity bound when it is central and easy to interpret. Leave detailed notation to the body.

Attach results to their conditions. Distinguish an average gain from a maximum gain and an absolute percentage-point change from a relative percentage change. Prefer “reduces runtime from 100 s to 40 s” or “achieves a 2.5× speedup” over an ambiguous “improves efficiency by 150%.” Use only the measurements supplied for the current study.

## Introduction and related work

Introduce the task early. Explain what current methods assume and why that assumption restricts their use in this setting. When an example helps, follow a few records or actions until the failure is observable. Reuse the example when introducing the mechanism.

A limitation describes the boundary of an existing approach. A challenge identifies a technical obstacle such as expensive verification or competing objectives. Connect each contribution to the obstacle it addresses.

Position related work where readers need it and the venue permits it. Summarize the common idea of each family, cite representative methods, then state the boundary relevant to the present problem. Compare assumptions, supported inputs, optimization targets, operations, and costs.

Use the citation style required by the venue. Attach a citation to the method or claim it supports. Use author-led citations when the specific historical contribution matters. Do not copy reference numbers from source papers or invent bibliography entries. Follow the [selection and verification rules](../sections/04-experiments-demo-conclusion.md) for published versions, target venues and bibliography formatting. A positioning table is useful only when the compared properties are well-defined and supported.

## Definitions, methods, algorithms, and theory

Give an intuitive explanation before a dense formalization. A definition typically specifies the given objects and domains, introduces symbols, states the relation or criterion, and explains its meaning. State the problem using its input, required output, objective, and feasibility conditions. Distinguish a definition from a proposition or a theorem.

Use an overview to connect major stages and their data dependencies. In each subsection, explain the local obstacle, the proposed operation and its inputs and outputs, then its effect on correctness or cost. Reference the relevant figure, equation, or algorithm where it answers a reader's question. Consider a worked example for an unfamiliar operation.

Give each algorithm a descriptive name, explicit inputs and outputs, meaningful procedure names, and consistent notation. Explain non-obvious choices and dependencies in the prose. Follow the venue's conventions for pseudocode and line numbers.

Provide assumptions and an exact claim before the proof. Choose the argument justified by the mathematics, such as induction, a monotone quantity, or a contraction bound. Explain the operational implication when useful. Establish correctness, completeness, convergence, approximation quality, and runtime separately where claimed.

Report time and space complexity using defined variables. Preserve conditions such as a bounded dimension, fixed model cost, finite candidate set, or an assumed distribution. Do not elevate a heuristic explanation to a proof or turn an additive bound into an exact optimum.

## Experimental analysis and conclusion

Organize experiments around the claims that need support. Depending on the study, this may call for comparisons of effectiveness, efficiency, scalability, parameter sensitivity, or downstream utility. Report studies actually performed.

Identify the figure or table and experimental setting. State the principal trend, cite representative numbers, and explain the relevant mechanism. Discuss exceptions that change the interpretation or intended use. Distinguish a measured cause from a plausible explanation.

For example, when one classifier has higher recall and lower precision at a given threshold, the choice depends on the relative cost of missed cases and false alarms. State the threshold and evidence supporting that tradeoff.

Close with the problem, decisive mechanism, and established outcome. Include future work when the study identifies a concrete direction. Keep all claims within the scope of the evidence presented.

## Translation and revision

Preserve the logic of the source. For example, “under these assumptions” limits a theorem, while “in these trials” limits an observation. Keep that distinction when translating or compressing a passage.

When translating into English, preserve the claim, assumptions, numerical scope, and terminology while rebuilding the English sentence. Consolidate repeated subjects and duplicated background. Keep an unresolved factual discrepancy outside the polished manuscript until it is resolved.

For final typesetting explicitly requested in this round, apply the [layout rules](../../04-typesetting/MODULE.md) to the latest full manuscript.
