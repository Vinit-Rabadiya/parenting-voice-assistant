# Sofia and LittleCare integration mapping

Sofia could use LittleCare's source-linked retrieval and safety checks within its
existing caregiver question flow. The Sofia terminology below follows the
November project review. The Sofia team would need to confirm the current
contracts and permissions before an integration trial.

| Sofia concept | LittleCare equivalent | Integration gap |
| --- | --- | --- |
| Caregiver account | Verified Firebase user with account-scoped records | Preserve Sofia's own authentication and authorisation. Resolve the child against the signed-in account before processing. |
| Child profile | Owned profile with date of birth and optional care context | Confirm which profile fields can be used and how users correct them. Keep identifying fields out of retrieval. |
| Developmental stage | Exact age in days and completed calendar months, with passage-level age bounds | A stage can span more than one age band. Use the date of birth to calculate exact age where available. Define the handling for incomplete age and out-of-scope profiles. |
| Consent record | Versioned processing consent and separate control for optional health notes | Confirm who records consent and which providers and purposes the notice covers. |
| Knowledge material | Versioned corpus with source links, age metadata and provenance | Confirm content reuse rights, updates and coverage. Map each reference to its source and applicable ages. |
| Question-answering API | Authenticated `POST /coach` with scope, age, vetted sources and response status | Define an adapter for Sofia's request and response fields. Expose urgent referrals and unsupported-language outcomes explicitly. |
| Safety validation | Input danger/crisis routing, English-language check and post-generation response checks | Run input checks before retrieval or generation. Preserve fixed referrals and substitution of answers that fail output checks. |
| Speech exercise | English transcription and editable draft before a coaching request | Check how Sofia hands off transcripts and displays citations or plays the final reply. Keep language coverage and speech evaluation explicit. |

Start with synthetic test profiles. Resolve consent and age, run input safety
checks, then retrieve eligible passages from a pinned corpus. Pass selected
sources to generation, check the answer and return source links with its status.
Measure age-boundary and urgent-routing cases before comparing relevance and
latency. Confirm Sofia's stage model, identity boundaries, source contract and
provider permissions before connecting live accounts.

[LittleCare workflow](product-workflow.md) · [API](api.md) · [Safety](safety.md)
