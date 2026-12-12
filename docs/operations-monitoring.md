# Privacy-preserving operational monitoring

On 1 December 2026 the Azure Container App reported Running with one minimum
and maximum replica. The public homepage and readiness endpoint returned HTTP 200.
On 4 December, a read-only check confirmed 30-day retention on the Log Analytics
workspace and its Container App console, system and HTTP log tables. The
workspace role listing showed one Owner assignment. The check found no workspace
export rules, metric alerts, log alerts or action groups in the resource group.

| Signal | Application fields | Use |
| --- | --- | --- |
| Request and task stages | Random request ID, normalized route, HTTP status, stage, outcome and duration | Diagnose errors and measure authenticated request latency |
| Retrieval and generation | Candidate and evidence counts, evidence character count, availability, selected provider or model, status and error class | Detect availability, evidence and provider regressions |
| Provider usage | Input, output, thought and total tokens, aggregated by provider and environment | Monitor shared provider use and reconcile with the administrator totals |
| Speech | Model, audio duration, language selection and processing time | Identify CPU-time regressions and concurrency pressure |

The reviewed application diagnostics omit account and child IDs, API keys,
caregiver text, feedback comments, audio and generated answers. Keep Azure
diagnostic access with designated operations staff. Application administrators
review feedback through its existing permission boundary. Use aggregate counters
and fixed error classes when configuring any external error sink.

Unexpected production request failures log a `request_failure` event with a random
request ID, a fixed route label, the exception class and whether the response
had started. A failure before headers returns a generic HTTP 500 with the same
request ID. A failure during a streamed response ends that response. Use the
request ID to correlate the failure with timing logs.

## Azure alert rules

The [alert template](../infra/azure-alerts.json) targets the existing Container
App and Log Analytics workspace. It defines two disabled rules by default.

- **Server errors.** At least three HTTP 5xx responses from one revision in five
  minutes by default. HTTP 429 responses are outside this metric filter.
- **Coaching latency.** The p90 server response completion time for one revision
  exceeds `coachingP90ThresholdMs` over 15 minutes. The rule requires at least ten
  completed responses by default. The `coaching_completed` log is emitted after
  the final response body on successful JSON requests and completed streams.
  It contains only elapsed seconds. Browser playback and recording time are
  measured separately.

Set `coachingP90ThresholdMs` from a baseline on the deployed revision. Set
`enabled=true` when creating or updating the rules to evaluate them. Supply the
resource ID of an existing Azure Monitor action group using `actionGroupId` to
send notifications. The group owner should confirm recipients and monitoring
costs. The alert results contain revision and aggregate values.

[Azure Container Apps metrics](https://learn.microsoft.com/azure/container-apps/metrics) ·
[Azure alert setup](https://learn.microsoft.com/azure/container-apps/alerts) ·
[Data retention](privacy.md#retention-and-deletion)
