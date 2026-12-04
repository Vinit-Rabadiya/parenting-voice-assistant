# LittleCare pilot privacy impact assessment draft

A pilot would use a child's age and caregiver observations to provide
age-appropriate baby-care guidance. On 1 December 2026 the hosted configuration
showed Groq primary and Gemini failover, both under non-personal testing flags.
The Azure check establishes the configured demo mode. Actual provider agreements,
Firebase permissions and pilot approval require confirmation.

| Risk | Current control | Pilot assessment |
| --- | --- | --- |
| A profile or chat reveals a child's identity or health details | Account-scoped storage, versioned consent, optional health notes, bounded context and server-side access | Confirm why each field is required. Default to excluding test results and other clinical notes unless a documented use justifies them. |
| An external service receives identifying context | Profile names and birth dates are excluded from the generated profile context. Query text and permitted reply context can reach the configured provider services. | Verify the actual processing terms, retention, access and location for each active provider and failover. Validate any minimisation measures on free text. |
| Deletion leaves copies outside application storage | Application account and data deletion are documented and tested. Operations and provider copies follow their own settings. | Confirm Firestore backup/PITR, log and export retention, provider handling and the deletion request owner. Test the documented path. |
| A child account or clinical detail is accessed by an unintended party | Firebase authentication, owned records, server-only Firestore access and restricted administrator views | Verify least-privilege cloud IAM, Firebase project separation, API key restrictions and staff access. Record residual risks and who accepts them. |
| Caregivers rely on unsafe or unsupported advice | Age scope, danger routing, language screening, output checks and source metadata | Review the independent reviewer findings and document the pilot's supported scope, escalation instructions and evaluation limits. |

A pilot decision should record processing purposes, data categories, the roles
of each service, necessity and alternatives, residual risks, the control owner
and evidence of review. Revisit the notice when processing changes. Record
actual retention settings with an owner and review date.

[ODPC assessment and children’s data guidance](https://odpc.go.ke/guidelines-2/index.html) ·
[Deployment modes](deployment.md#deployment-modes) · [Application retention](privacy.md#retention-and-deletion)
