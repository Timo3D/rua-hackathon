# OpenAI for the table-cleaning assistant

For the [MVP](ideas.md#tier-1-demo), compare the reference photo with the current table and select the marked spot holding the extra item. Keep the poses in [poses/](../poses/). Live gestures and speech are stretch goals.

Constraint: OpenAI models and tools only. Goal: as little latency as possible. Researched 19 Dec 2026; check the linked docs again on the day.

## Skydive: not usable

Skydive (released 14 Dec 2026) is a mode in the ChatGPT desktop app that operates your computer by voice, using a live video stream of the screen. It has no API or developer access, so it can't drive the arm.

## What we can use

### GPT-Live-1.2: real-time voice and video

Released 18 Dec 2026. Full-duplex voice with live video, over WebRTC.

- Model `gpt-live-1.2`, endpoint `POST /v1/live/sessions`.
- **Video** goes in as an H.264 WebRTC track. The model samples and resizes frames, so it can miss quick movements and small text. Use it for conversation and scene understanding, not precise positioning.
- **Function calls** go through delegation. With `delegation.type: "responses"`, the live model hands work to a Responses model (`delegation.responses.model`) that has our robot tools in `delegation.responses.tools`. We run the tool, send `function_call_output`, then `response.create`. The live voice keeps talking while the arm moves.
- `delegation.type: "client"` gives the work to our own code instead, and we feed results back with `session.commentary.append` (spoken) or `session.thinking.append` (not spoken).
- Price: about $0.07/min with video, $0.05/min audio only, $0.02/min standby. Backend model tokens are billed separately.
- The docs don't publish latency figures, GA status or rate limits.

Docs: [Live guide](https://developers.openai.com/api/docs/guides/live), [delegation](https://developers.openai.com/api/docs/guides/live-delegation.md), [model page](https://developers.openai.com/api/docs/models/gpt-live-1.2), [announcement](https://openai.com/index/introducing-gpt-live-1-2/).

### Ultrafast service tier: faster planning calls

- Add `"service_tier": "ultrafast"` to a Responses API call. Best over the Responses WebSocket (`client.responses.connect()` in Python) for agent loops with many tool calls.
- Open to all API users for `gpt-6-astra` and `gpt-6.1-sol`. `gpt-6.2-astra` and `gpt-6.2-sol` depend on the organisation's limits.
- **`gpt-6.3-astra`, the RUA example's default, isn't listed.**
- The docs don't say explicitly whether image input and function calling work on this tier. Test before relying on it.

Docs: [Ultrafast mode](https://developers.openai.com/api/docs/guides/ultrafast-mode).

### Other pieces

- **Transcription only:** `gpt-live-transcribe`, $0.017/min, via `v1/realtime/transcription_sessions`.
- **RUA's adapter:** `OpenAIRobotTools` on the Responses API ([rua-cheatsheet.md](rua-cheatsheet.md)).

## Test tonight

- [ ] The key can call `gpt-6.3-astra` and `gpt-live-1.2`
- [ ] `service_tier: "ultrafast"` with an image input and a function tool, on `gpt-6-astra`
- [ ] A GPT-Live session with Responses delegation calling one dummy tool
- [ ] Rough latency for each, written here
