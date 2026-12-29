<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="media/readme/soai-wordmark-dark.webp">
<source media="(prefers-color-scheme: light)" srcset="media/readme/soai-wordmark-light.webp">
<img src="media/readme/soai-wordmark-dark.webp" width="420" alt="SoAI">
</picture>
</p>

<p align="center"><strong>Smart Orchestrator for Artificial Intelligence</strong></p>

SoAI manages local inference engines as plugins. Install llama.cpp, Ollama or vLLM, connect cloud providers and share models across machines. Your apps keep the same OpenAI-compatible or Anthropic-compatible API as you change engines.

In the multi-user WebUI, you can ask an agent to fix a bug, schedule a morning briefing or benchmark the GPU running your model. You choose the tools it can use and which actions need your approval.

<p align="center">
<a href="https://soai.to/#download"><img src="media/readme/download-soai.svg" alt="Download SoAI" height="38"></a>
<a href="https://soai.to/documentation/"><img src="media/readme/documentation.svg" alt="Documentation" height="38"></a>
</p>
<p align="center">
<a href="https://github.com/GetSoAI/SoAI"><img src="https://img.shields.io/github/v/release/GetSoAI/SoAI?label=RELEASE&amp;color=153e75&amp;labelColor=153e75&amp;style=flat" alt="Latest published SoAI release" height="20"></a>
<img src="media/readme/supported-platforms.svg" alt="Linux, Windows and macOS" height="20">
<img src="media/readme/supported-languages.svg" alt="22 UI languages" height="20">
<a href="LICENSE.md"><img src="media/readme/source-available-license.svg" alt="Source-available license" height="20"></a>
</p>

![SoAI dashboard](media/readme/soai-dashboard.webp)

## Install SoAI with one command

Linux and macOS support x64 and ARM64. Windows requires x64. Check the [system requirements](#system-requirements) before choosing a local model.

Find the Windows installer, archives and signed release manifests under Releases in the [SoAI project](https://github.com/GetSoAI/SoAI). The [documentation](https://soai.to/documentation/) covers verification, service installation, updates and account recovery.

### Linux

```bash
curl -fsSL https://soai.to/install/linux | bash
```

### Windows (PowerShell)

```powershell
Set-ExecutionPolicy Bypass -Scope Process -Force; irm https://soai.to/install/windows | iex
```

### macOS (experimental)

```bash
curl -fsSL https://soai.to/install/mac | bash
```

### Start your first conversation

1. Launch SoAI with `soai` on Linux, `sudo /Library/SoAI/soai.command` on macOS or the SoAI desktop icon on Windows.
2. Open the WebUI at [http://localhost:5090](http://localhost:5090) on the host and complete the setup wizard.
3. Choose whether to run models locally, connect to cloud providers or use both. SoAI can recommend a compatible engine and models based on your hardware.
4. Follow the guided setup to install your engine and download a model or connect to a provider.
5. Select **Chat** and send your first message.

If you skip guided setup, you can install engines or configure providers in **Plugins**, then download or import models in **Models**.

> For a private deployment, you can [provision the first administrator and require API keys from startup](#api-authentication).

## Models and GPUs

When browsing models in SoAI, compare model sizes and quantizations to see what fits your hardware. If you already have model files, upload them or point SoAI at their directory. SoAI saves settings for each model and starts its backend when a request arrives.

| Bundled plugin | Use it for |
| --- | --- |
| llama.cpp | Running GGUF models on CPUs or supported GPUs, including Apple silicon via Metal |
| Ollama | Running a managed Ollama server or connecting to Ollama Cloud |
| vLLM | Serving multiple requests in parallel on supported systems |
| External | Connecting to OpenAI-compatible services such as OpenRouter, Groq, Together AI or another SoAI server |
| Embedding | Creating embeddings with dedicated GGUF models |
| Whisper | Transcribing speech |
| MeloTTS | Generating speech in multiple languages |

### Bring your own inference engine

If an engine already serves an OpenAI-compatible API, connect it through External. For native control over installation, model loading and GPU selection, build a `.soaiplugin` package with the Plugin SDK. Install it from a file or URL in **Plugins**.

You can ask a SoAI agent to help build the plugin. The `soai_documentation` tool lets it search the manuals bundled with your installation, including the SDK reference and a sample development prompt. Give it the engine's source or documentation and ask it to build and test the package in a disposable SoAI instance.

### Load balancing and failover

Connect other SoAI servers through External, then group local and remote models under one virtual model name, such as `code`. Your editor can send requests to that name whether the model runs on your desktop or another machine.

Choose **Load balancing** to distribute requests across eligible models or **Failover** to try another model after a failure. Failover applies before the response starts streaming.

On a machine with both NVIDIA and AMD cards, for example, you can run a CUDA backend on one and a ROCm backend on the other. Clone a supported plugin to run separate instances in parallel and assign each its own GPU. Combining cards from different vendors for a single inference requires a runtime that supports those devices together.

## Chat and agents

![SoAI Chat page with a model conversation and workspace controls](media/readme/soai-chat.webp)

If you use Codex, Claude Code or OpenCode, the workflow will feel familiar. Use Plan to review the steps before switching to Execute. Follow file changes, tool arguments, results and subagent activity in the conversation. You can steer the agent or stop a run at any point.

Choose from over 120 built-in tools for local and remote models that support tool calling. For a code review, give the agent file search and read access. For a fix, add editing tools and a shell to run tests. For invoice processing, leave the shell off. The agent can find invoices in your workspace and convert them to PDF with dedicated file tools.

Users can work in separate folders or share a workspace with read or write permissions. With private chat enabled, choose **Users** in Chat to exchange messages and files directly. Index larger document collections in the knowledge base so agents can retrieve relevant passages.

<details>
<summary>Conversation history, voice and other WebUI features</summary>

Compare replies to the same prompt, switch models between turns or clone a conversation before trying a different direction. Editing a message or regenerating a reply removes later turns. When SoAI summarizes older messages to fit the model's context, you can still read the entire conversation and export it as JSON or PDF.

Drafts sync across devices. With speech models configured, you can dictate messages, listen to replies or start a hands-free call. Studio creates and edits images, and Translate handles text translation.

SoAI supports 22 languages. On larger screens, you can work in up to 3 panes side by side. Chat, Logs, Terminal and Hardware can also open in separate windows.

</details>

### Scheduled tasks and messaging

![SoAI Automations calendar with scheduled work](media/readme/soai-automations.webp)

For a morning briefing, ask an agent to check your calendar, summarize unread mail and draft replies for review. An automation can run several steps once or on a schedule, with its own model, workspace, tools, approval rules and time limit.

Track runs in the calendar and open the results in Chat. Each conversation remains available after you delete the automation.

Connect mail over IMAP, POP3 and SMTP, or use CalDAV for events and invitations. Telegram, WhatsApp and Discord threads appear in Chat, with replies sent back through the same service.

### While you're away

Work continues on the server when you close the WebUI. Agents can send notifications, ask questions and pause for approval. They wait for your response up to the configured time limit. For website sign-ins, an agent can request a login through the vault. The model gets a reference, and SoAI fills in the credentials.

With background notifications enabled, [SoAI Connect](https://github.com/GetSoAI/SoAI_Connect) delivers alerts directly from your server to your Android device. Open the conversation on your phone to answer a question or approve the next step.

## Hardware and reliability

![SoAI Hardware page showing live host monitoring](media/readme/soai-hardware.webp)

Monitor CPU, memory and disk usage alongside network traffic and live readings from NVIDIA, AMD and Intel GPUs. Review historical charts or export the readings as CSV.

**SoAI Bench** runs standard benchmarks and stress tests. Compare performance, temperature and power draw across runs, or share a score on the [leaderboard](https://soai.to/soaibench-leaderboard.html). On supported NVIDIA cards, you can adjust power limits, clock speeds and fans, then save up to 3 presets per GPU.

In an administrator conversation, enable the hardware tools in Execute mode and ask the agent to benchmark the GPU serving its own model. With your approval, it can adjust supported settings, including overclocking, run a stress test and compare the results with the baseline.

### Queues, recovery and backups

SoAI queues requests, limits concurrent work per user and plugin, and unloads idle backends to free memory. Identical requests can share an inference run while it's in progress. Disk reservations keep simultaneous downloads, uploads and backups from counting the same free space twice.

SoAI completed 5,000+ concurrent chat requests across llama.cpp and vLLM, and 5,000+ concurrent embedding requests, with 100% completion in both tests. Scheduler stress testing covered 1 million+ admissions, 250,000+ cancellations and 50,000+ simultaneous purge attempts. Throughput testing recorded peaks above 200,000 tokens per second.

Plugin Guardian tries to recover unresponsive backends and quarantines plugins when recovery fails. A circuit breaker pauses new requests to a failing local plugin while other plugins continue serving requests.

Schedule backups or start one manually in the WebUI. SoAI validates the archive before replacing active files during a restore.

## Connect your applications

Use SoAI with Codex, Cursor, Claude Code, Open WebUI or LibreChat. For an OpenAI-compatible client on the same machine, set the base URL to `http://127.0.0.1:5090/v1`. Choose a model ID from `/v1/models`, which lists configured models even when their backends are stopped.

<details>
<summary><strong>Supported endpoints and client configuration</strong></summary>

| Capability | Endpoint |
| --- | --- |
| Chat completions | `/v1/chat/completions` |
| Responses | `/v1/responses` |
| Anthropic Messages | `/v1/messages` and `/v1/messages/count_tokens` |
| Legacy completions | `/v1/completions` |
| Models | `/v1/models` |
| Embeddings | `/v1/embeddings` |
| Image generation, editing, and variations | `/v1/images/*` |
| Audio transcription, translation, and speech | `/v1/audio/*` |
| Files | `/v1/files/*` |

Available operations depend on the plugin and model. Anthropic-compatible clients can send the same SoAI API key in `x-api-key` or as a bearer token.

</details>

<details>
<summary><strong>API request examples</strong></summary>

```bash
curl http://127.0.0.1:5090/v1/models
```

Send a chat request with a model identifier returned by `/v1/models`:

```bash
curl http://127.0.0.1:5090/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"YOUR_MODEL_ID","messages":[{"role":"user","content":"Reply with one sentence."}]}'
```

Add `-H "Authorization: Bearer YOUR_API_KEY"` if you configured API keys.

</details>

### Tools and terminal access

A coding agent can keep its own model and use SoAI's tools, resources and prompts through the Model Context Protocol (MCP). Connect to `/mcp` over Streamable HTTP with a personal access token created in the WebUI. SoAI agents can also use tools from external MCP servers.

To run a command-line agent directly on the SoAI host, open Terminal in the WebUI.

### API authentication

To require keys from the first start, set `SOAI_REQUIRE_OPENAI_API_KEY=1` in the server or service environment. On a fresh installation with an initialized database, you can create the first administrator while SoAI is stopped. Run the launcher with `--provision-initial-user USERNAME` and enter the password at the prompts. For automated setup, add `--password-stdin`.

By default, `/v1/*` opens after account setup and requires authentication as soon as you create a key. Revoking a key keeps authentication enabled. Deleting all keys restores open access unless you require keys at startup. Copy each key when it's shown at creation and set expiration dates or usage quotas as needed.

## System requirements

| Resource | Minimum | Recommended |
| --- | --- | --- |
| CPU (x64 examples) | Intel Core i5-2500 or AMD FX-6100 (AVX) | Intel Core i7-6700 or AMD Ryzen 5 1600 |
| RAM | 8 GB | 16 GB |
| Storage | 128 GB SATA SSD | 512 GB NVMe SSD |
| GPU | Optional | A GPU supported by your backend with enough VRAM for your workload |

Supported systems include Debian 12 and 13, Ubuntu 24.x and 26.x, Windows 11, Windows Server, and macOS (experimental). Larger models, longer contexts and more simultaneous requests increase memory requirements. Allow extra disk space for backends, downloads and backups.

## Privacy and offline use

Local models process prompts on the host. SoAI collects no product analytics, telemetry or crash reports. It also sets telemetry opt-outs for dependencies including Hugging Face Hub and ONNX Runtime. The agent's browser blocks ads by default using EasyList.

Remote providers and online tools can receive the content you send them. Offline mode restricts network access to loopback, private and link-local addresses. You can keep using installed models over your LAN while downloads, updates, backend installation and mail and calendar sync are paused.

## License and support

[SoAI Core](LICENSE.md) is source-available. Personal Use is free for individuals and their households, including guests, with no paid key or deployment limit. Each release becomes available under the MIT License on its [Change Date](CHANGE_DATES.md), 4 years after its first public distribution. The bundled plugins and SoAI Connect use the MIT License.

See [SoAI licensing](https://soai.to/licensing/) for commercial terms, organizational use and current availability.

Read the [release notes](RELEASE_NOTES.md) or report bugs in Issues on the [SoAI project](https://github.com/GetSoAI/SoAI). Report suspected vulnerabilities privately through the [security policy](SECURITY.md). For privacy inquiries, see [PRIVACY.md](PRIVACY.md).
