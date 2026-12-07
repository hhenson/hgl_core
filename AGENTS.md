# Core rules

- Before every push, check the branch's PR state on GitHub. If its previous PR
  is merged, fetch `origin/main`, start a fresh `codex/` branch from it, and carry
  forward only the new changes. Do not push follow-up commits to a merged PR's
  branch; open a new PR for the fresh branch.
- Keep documents and discussions terse. Avoid extended dialogue.
- Read the [foundation](spec/foundation.md). Label agreed and proposed text.
  Keep open questions and decision checklists in this repository's issue tracker,
  outside specification and explanation documents. Do not turn proposed API rows
  into requirements without a decision.
- Use `spec/` for rules, examples/APIs, and useful diagrams. Add explanations
  under `explanations/` only when a concept needs detailed justification.
- Put runtime native declarations in `hgl/native/`; core HGL bodies and required
  native implementation parts in `hgl/core/`. Add target source only as required.
- Keep portable conformance in `tests/conformance/`: compiler cases in the
  language pack's `accepted/` and `rejected/` modules (or, when a case needs
  multiple modules or named parts, one complete program per directory under
  `language/accepted/programs/<id>/` or `language/rejected/programs/<id>/`),
  and engine cases in `runtime/`. Keep tests of core's own code in
  `tests/core_conformance/`. Nothing under `tests/` is part of core: core's
  source is `hgl/`. Author shared cases in HGL, using public core surfaces.
  Attach the rule, status and expectation to each case as described in
  `tests/conformance/README.md`. Core operators and the eval harness have their
  own core conformance tests. Do not claim execution for a document example.
- Document every exported declaration of `hgl/` as [DOCUMENTING.md](DOCUMENTING.md)
  says, from its page in `spec/`.
- Define observable obligations before target symbols or internal layouts.
  Native adapters must preserve shared expected results.
- Core has no optional-library dependency. Keep the test host's privileges
  separate from the API available to ordinary HGL programs.
- Use the [language specification](https://github.com/hhenson/hgl_spec) directly.
  Require no historical repository or experiment record to understand core.
- Report the exact tests run, skipped scope, and unresolved capabilities.
