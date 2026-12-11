# Pi Durable contract notes (locked from 1.8.0)

These notes record the vendor API signatures the host actually uses. They were
read from the installed `@earendil-works/*` 1.8.0 packages and are exercised by
`test/spike.mjs`. Re-verify every entry when upgrading.

## Imports

```js
import {
  Harness, MemoryStorage, ROOT_CONVERSATION_ID,
  createRegistry, defineExtension, defineTool,
} from "@earendil-works/pi-durable";
import { openNodeSqliteStorage } from "@earendil-works/pi-durable/storage/sqlite/node";
import { createModels, fauxProvider, fauxAssistantMessage, fauxToolCall } from "@earendil-works/pi-ai";
import { openAICompletionsApi } from "@earendil-works/pi-ai/api/openai-completions.lazy";
import { BACKGROUND_CONTEXT } from "@earendil-works/chord/context";
```

## Harness

- `Harness.open(storage, { models, registry, ... }, context) => Promise<Harness>`
- `harness.resume()` — starts the scheduler; idempotent; safe after reopen.
- `harness.root(context, { agent?, init? }) => Promise<Conversation>`; creates the
  root conversation if absent. `agent` is an `AgentChange`:
  `{ model: { provider, modelId }, instructions, cwd, thinkingLevel, tools, ... }`.
- `harness.conversation(id, context) => Promise<Conversation | undefined>` — lookup
  by id only. **No list-all API was found in 1.8.0**, so the host keeps the root id.
- `harness.usage(context) => Promise<UsageState>` — session total token/cost.
- `harness.close(context) => Promise<void>`.

## Conversation

- `conv.id`
- `conv.submit(draft, context) => Promise<Submission>`
- `conv.entries(query, limit, cursor, context) => Promise<Page<EntryRecord, Cursor>>`
- `conv.watch(context, window?) => Promise<WatchHandle<ConversationView>>`
  - `watch.value`, `watch.start(async (call, ctx) => ...)`, `watch.stop()`.
  - `window = { min?: 50, max?: 100, from?: EntryId }`.
- `conv.waitForIdle(context) => Promise<void>`.

## Submission

- `SubmissionDraft` variants: `{ type: "input", content, requestId?, whenBusy? }`,
  `{ type: "write", entry }`, `{ type: "continue" }`.
- `requestId` is the idempotency key: resubmitting it returns the existing
  submission.
- `submission.wait(context) => Promise<SettledSubmissionRecord>`.

## Observation (adapter API)

- `harness.observeConversation(id, observer, context, window?) =>
  Promise<Observation<ConversationView>>`
- `harness.observeTaskGraph(observer, context) => Promise<Observation<TaskGraph>>`
- `observer = { advance(call, ctx), end(end) }`; `advance` must be synchronous and
  must not await. `call.kind` is `"value"` with `{ value, ops }` (a view never
  sends `failed`; failures end the observer).
- `observation.value` is the value at attachment; `observation.detach()` is
  idempotent.
- `ConversationView = { conversation, entries, before?, docs }`.
- Prefer `conv.watch()` for the host: its `WatchHandle` already serializes calls
  and folds changes while the listener runs.

## Tools

- `defineTool({ name, description, parameters, execute, replay?, ... })`.
- `parameters` is any JSON Schema object; the harness validates args before
  `execute`.
- `execute(args, api, context) => Promise<ToolExecutionResult | ToolPark>`.
- `ToolExecutionResult = { output?, structuredOutput?, isError?, details?,
  diagnostics?, usage?, control? }`; `output` is the model-visible content array,
  e.g. `[{ type: "text", text: "..." }]`.
- Register through `defineExtension({ name, tools })` + `registry.install(ext)`.
- Only tools in the registry are offered; there are no built-in tools unless
  `@earendil-works/pi-durable/tools` (`CodingTools`) is installed. The host must
  not install it.

## Models / providers

- `const models = createModels(); models.setProvider(provider);`
- Faux provider (tests): `const faux = fauxProvider(); faux.setResponses([...]);`
  `faux.provider`, `faux.getModel()`, `fauxAssistantMessage()`, `fauxToolCall()`.
- OpenAI-compatible local endpoint: `createProvider` from
  `@earendil-works/pi-ai/models` with `{ id, name, baseUrl, auth, models,
  api: openAICompletionsApi() }`.
  - `auth` needs a `ProviderAuth`; the simplest reuse is
    `openaiProvider().auth` (reads `OPENAI_API_KEY`), with the host setting
    `process.env.OPENAI_API_KEY` from its own station-side config before the
    first request. A custom `ApiKeyAuth` object also works but its helper
    (`envApiKeyAuth`) is not exported through the package exports map.
  - A chat `Model` entry needs `{ id, name, api: "openai-completions", provider,
    baseUrl, input: ["text"], cost, reasoning, contextWindow, maxTokens }`.
- `ModelRef = { provider, modelId }`.

## Gotchas

- A faux assistant message that carries a tool call must set
  `{ stopReason: "toolUse" }`; the default `"stop"` makes the harness end the run
  without executing the call. This only affects tests.
- `observeConversation` / `observeTaskGraph` return a promise of an
  `Observation`, not a synchronous `.value`.
- `usage()` is async.
- A read-only storage open (`{ readOnly: true }`) exists for viewers; the host is
  the single writer.
- SQLite storage is WAL; keep the state file on local disk (not a network share).
- `openaiProvider` is exported from `@earendil-works/pi-ai/providers/openai`, not
  from the package root.
- Station config comes from `<state-dir>/config.json` (or `LABOPS_CONFIG`), with
  environment variables taking precedence. The installer restricts the file ACL
  to the service account + Administrators.
- Durable is experimental: pin 1.8.0 and re-run `test/spike.mjs` plus the unit
  tests before any upgrade.
