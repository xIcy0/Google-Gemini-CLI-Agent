# Google Gemini CLI Agent

A lightweight Python CLI agent for Termux that talks directly to the Gemini API using the standard library (`urllib`)—no heavy SDKs or complex native build dependencies required.

## Prerequisites

- Termux (or a Linux/macOS shell)
- Python 3.8+
- A Gemini API key

## Installation

1. Clone the repository and enter the directory:

   ```bash
   git clone [https://github.com/xIcy0/Google-Gemini-CLI-Agent.git](https://github.com/xIcy0/Google-Gemini-CLI-Agent.git)
   cd Google-Gemini-CLI-Agent
   ```

2. Add your API key to `api.txt` (ignored by Git via `.gitignore`):

   ```bash
   nano api.txt
   ```

   Paste your API key, then save and exit (`Ctrl+O`, `Enter`, `Ctrl+X`).

3. Add a convenient alias to `~/.bashrc`:

   ```bash
   echo "alias gemini='python ~/Google-Gemini-CLI-Agent/GeminiAgent.py'" >> ~/.bashrc
   source ~/.bashrc
   ```

## Usage

Run the agent from anywhere in your shell:

```bash
gemini
```
## Warnings & Notes

- **Free Tier & `/search` / `/update`:** Google Search grounding (`google_search`) used by `/search` and `/update` can fail or hit rate/quota limits (`429`) on free-tier API keys or unsupported models. If `/update` or `/search` errors out, toggle web search off with `/search` and use regular prompts.
- **Shell Command Timeout:** `/run` defaults to a short timeout (e.g., `30` seconds in `GeminiAgentRelease.py`, or longer in newer edits) so hanging commands don't lock up your terminal. You can search for `timeout=` in your script and change the number to whatever fits your workflow.
- **Keep `api.txt` Local:** Make sure `api.txt` stays untracked and listed in `.gitignore` so you never accidentally push an API key to GitHub.
- **Please dont forget to do** `"export GEMINI_API_KEY="your_key_here"` **inside** `~/.bashrc`


## License

This project is licensed under the MIT License—see the [LICENSE](LICENSE) file for details.
