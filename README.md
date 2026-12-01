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
   echo "alias gemini='python ~/Google-Gemini-CLI-Agent/gemini_agent.py'" >> ~/.bashrc
   source ~/.bashrc
   ```

## Usage

Run the agent from anywhere in your shell:

```bash
gemini
```

## License

This project is licensed under the MIT License—see the [LICENSE](LICENSE) file for details.
