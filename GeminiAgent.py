from datetime import datetime
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
BRIGHT_CYAN = "\033[96m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
MAGENTA = "\033[35m"
RED = "\033[31m"
GRAY = "\033[90m"
BG_DARK = "\033[48;5;236m"

CODE_TOKEN_RE = re.compile(
    r"(?P<comment>#[^\n]*|//[^\n]*)"
    r"|(?P<string>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')"
    r"|(?P<keyword>\b(?:def|class|import|from|return|if|elif|else|for|while|break|continue|"
    r"try|except|finally|with|as|pass|raise|yield|lambda|async|await|in|is|not|and|or|"
    r"True|False|None|true|false|null|val|var|fun|const|let|function|public|private)\b)"
    r"|(?P<number>\b\d+(?:\.\d+)?\b)"
)

INLINE_RE = re.compile(r"(`[^`]+`|\*\*[^*]+\*\*)")
CODE_BLOCK_RE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)

MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash-lite"]

BLOCKED_CMD_PATTERNS = [
    r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+(/($|\s)|/\*|/sdcard\b|/storage\b|/system\b|/data\b|~($|\s|/))",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;?\s*:",
    r">\s*/dev/(sd|nvme|mmcblk|block)",
    r"\bfastboot\s+(erase|format|flash)\b",
    r"\bchmod\s+-R\s+777\s+/($|\s)",
]

FLAGGED_CMD_PATTERNS = [
    (r"\brm\b", "file deletion (rm)"),
    (r"\badb\b", "ADB device command"),
    (r"\bsu\b|\bsudo\b", "elevated privileges"),
    (r"\bmv\b", "moving/overwriting files (mv)"),
    (r"\bchmod\b|\bchown\b", "permission/ownership change"),
    (r"\bkill\b|\bpkill\b", "process termination"),
    (r"\bgit\s+(reset\s+--hard|clean\s+-fd|push\s+--force)\b", "destructive git operation"),
]


def highlight_code_line(line: str) -> str:
    def repl(match: re.Match) -> str:
        kind = match.lastgroup
        val = match.group(0)
        if kind == "comment":
            return f"{GRAY}{val}{RESET}"
        if kind == "string":
            return f"{GREEN}{val}{RESET}"
        if kind == "keyword":
            return f"{MAGENTA}{val}{RESET}"
        if kind == "number":
            return f"{YELLOW}{val}{RESET}"
        return val

    return CODE_TOKEN_RE.sub(repl, line)


def style_inline(text: str) -> str:
    def repl(match: re.Match) -> str:
        token = match.group(0)
        if token.startswith("`") and token.endswith("`"):
            return f"{BG_DARK}{BRIGHT_CYAN} {token[1:-1]} {RESET}"
        if token.startswith("**") and token.endswith("**"):
            return f"{BOLD}{token[2:-2]}{RESET}"
        return token

    return INLINE_RE.sub(repl, text)


class StreamRenderer:
    def __init__(self):
        self.buf = ""
        self.in_code = False

    def feed(self, chunk: str):
        self.buf += chunk
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self._render_line(line)

    def flush(self):
        if self.buf:
            self._render_line(self.buf)
            self.buf = ""
        if self.in_code:
            print(f"  {GRAY}└────────────────────────────────────────{RESET}")
            self.in_code = False

    def _render_line(self, line: str):
        stripped = line.lstrip()
        if stripped.startswith("```"):
            if not self.in_code:
                lang = stripped[3:].strip() or "code"
                self.in_code = True
                bar = "─" * max(4, 38 - len(lang))
                print(f"  {GRAY}┌─ {BRIGHT_CYAN}{lang}{GRAY} {bar}{RESET}")
            else:
                self.in_code = False
                print(f"  {GRAY}└────────────────────────────────────────{RESET}")
            return

        if self.in_code:
            print(f"  {GRAY}│{RESET} {highlight_code_line(line)}")
            return

        if stripped.startswith("### "):
            print(f"{BOLD}{CYAN}{style_inline(stripped[4:])}{RESET}")
        elif stripped.startswith("## "):
            print(f"\n{BOLD}{BRIGHT_CYAN}{style_inline(stripped[3:])}{RESET}")
        elif stripped.startswith("# "):
            print(f"\n{BOLD}{BRIGHT_CYAN}{style_inline(stripped[2:])}{RESET}")
        elif re.match(r"^\s*[-*]\s+", line):
            indent = len(line) - len(stripped)
            print(f"{' ' * indent}{BRIGHT_CYAN}•{RESET} {style_inline(stripped[2:])}")
        else:
            print(style_inline(line))


def read_file_safe(filename: str) -> str | None:
    if not os.path.exists(filename):
        print(f"{RED}[System: File not found: '{filename}']{RESET}")
        return None
    try:
        with open(filename, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except Exception as e:
        print(f"{RED}[System: Could not read '{filename}': {e}]{RESET}")
        return None


def write_file_safe(filename: str, content: str):
    if os.path.exists(filename):
        confirm = input(f"{YELLOW}Overwrite '{filename}'? (y/N): {RESET}").strip().lower()
        if confirm != "y":
            print(f"{DIM}[System: Write cancelled]{RESET}")
            return
    parent = os.path.dirname(filename)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(filename, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"{GREEN}[System: Saved '{filename}' ({len(content)} bytes)]{RESET}")


def extract_last_code_block(text: str) -> str | None:
    blocks = CODE_BLOCK_RE.findall(text)
    return blocks[-1] if blocks else None


def load_context_files(user_input: str) -> str:
    file_mentions = re.findall(
        r"[\w\./-]+\.(?:py|js|ts|html|css|txt|json|md|sh|java|kt|kts|gradle|xml|toml|yaml|yml|properties|pro|c|cpp|h)",
        user_input,
    )
    context_files_content = ""
    seen = set()

    for filename in file_mentions:
        if filename in seen or not os.path.exists(filename):
            continue
        seen.add(filename)
        content = read_file_safe(filename)
        if content is not None:
            context_files_content += f"\n--- Contents of {filename} ---\n{content}\n"
            print(f"{DIM}[System: Fed '{filename}' into context]{RESET}")

    return context_files_content


def get_cwd_summary() -> str:
    cwd = os.getcwd()
    try:
        entries = sorted(os.listdir(cwd))[:25]
        items = ", ".join(entries) if entries else "(empty)"
    except Exception:
        items = "(unreadable)"
    return f"Working directory: {cwd}\nTop-level files/folders: {items}"


def get_history_stats(history: list) -> tuple[int, int]:
    total_chars = sum(len(p.get("text", "")) for m in history for p in m.get("parts", []))
    approx_tokens = total_chars // 4
    return len(history), approx_tokens


def check_command_safety(cmd: str) -> tuple[str, str | None]:
    for pat in BLOCKED_CMD_PATTERNS:
        if re.search(pat, cmd, re.IGNORECASE):
            return "BLOCKED", "Matches destructive system/storage wipe pattern."
    reasons = [label for pat, label in FLAGGED_CMD_PATTERNS if re.search(pat, cmd)]
    if reasons:
        return "FLAGGED", ", ".join(reasons)
    return "SAFE", None


def run_shell_command(cmd: str):
    status, reason = check_command_safety(cmd)
    if status == "BLOCKED":
        print(f"{RED}[BLOCKED] Refusing to run '{cmd}': {reason}{RESET}")
        return
    if status == "FLAGGED":
        print(f"{RED}{BOLD}[FLAGGED - HIGH RISK]{RESET} {YELLOW}Detected: {reason}{RESET}")
        confirm = input(f"{YELLOW}Type YES (all caps) to execute '{cmd}': {RESET}").strip()
        if confirm != "YES":
            print(f"{DIM}[System: Cancelled]{RESET}")
            return
    else:
        confirm = input(f"{YELLOW}Execute '{cmd}'? (y/N): {RESET}").strip().lower()
        if confirm != "y":
            print(f"{DIM}[System: Cancelled]{RESET}")
            return

    print(f"{DIM}[System: Executing...]{RESET}")
    try:
        res = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=30)
        if res.stdout:
            print(res.stdout, end="" if res.stdout.endswith("\n") else "\n")
        if res.stderr:
            print(f"{RED}{res.stderr}{RESET}", end="" if res.stderr.endswith("\n") else "\n")
        print(f"{DIM}[System: Exit code {res.returncode}]{RESET}")
    except Exception as e:
        print(f"{RED}[System: Execution failed: {e}]{RESET}")


def copy_to_clipboard(text: str) -> bool:
    for tool in (["termux-clipboard-set"], ["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
        if shutil.which(tool[0]):
            try:
                p = subprocess.Popen(tool, stdin=subprocess.PIPE)
                p.communicate(input=text.encode("utf-8"))
                return p.returncode == 0
            except Exception:
                continue
    return False


def build_system_instruction(now_str: str, search_enabled: bool) -> dict:
    search_note = (
        "Live Google Search is ENABLED for this turn; use it for current events or recent releases."
        if search_enabled
        else "Live Google Search is OFF (the user can toggle it with /search or /update)."
    )
    return {
        "parts": [
            {
                "text": (
                    "You are an AI assistant running inside an interactive terminal CLI. "
                    "Keep answers concise, terminal-friendly, and formatted with clean Markdown "
                    "headings, bullets, and fenced code blocks.\n"
                    "The user's CLI supports: /read <file>, /write <file>, /optimize <file>, "
                    "/fixsyntax <file>, /rewrite <file>, /cleanproject, /run <cmd>, /copy, "
                    "/savechat [file], /stats, /search, /update, /clear, and /exit.\n"
                    "SAFETY CONTRACT: Never suggest or generate destructive shell commands "
                    "(such as rm -rf /, rm -rf /sdcard, rm -rf ~, mkfs, dd, fastboot erase/format, "
                    "or blind recursive deletes). Always prefer safe, narrowly scoped commands. \n"
                    f"Current date and time: {now_str}.\n"
                    f"{get_cwd_summary()}\n"
                    f"{search_note}"
                )
            }
        ]
    }

def send_prompt(
    api_key: str,
    history: list,
    prompt: str,
    search_enabled: bool = False,
    now_str: str | None = None,
) -> str | None:
    history.append({"role": "user", "parts": [{"text": prompt}]})
    if now_str is None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    body = {
        "contents": history,
        "systemInstruction": build_system_instruction(now_str, search_enabled),
    }
    if search_enabled:
        body["tools"] = [{"google_search": {}}]

    payload = json.dumps(body).encode("utf-8")
    reply_chunks = []
    sources = []
    seen_urls = set()

    for model_name in MODELS:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:streamGenerateContent?alt=sse&key={api_key}"
        )
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        renderer = StreamRenderer()
        reply_chunks.clear()
        sources.clear()
        seen_urls.clear()

        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                tag = f" {CYAN}[Web Search]{RESET}" if search_enabled else ""
                print(f"\n{BOLD}{GREEN}AI ({model_name}):{RESET}{tag}")
                for raw_line in resp:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk_json = line[5:].strip()
                    if not chunk_json:
                        continue
                    data = json.loads(chunk_json)
                    for cand in data.get("candidates", []):
                        for part in cand.get("content", {}).get("parts", []):
                            text = part.get("text")
                            if text:
                                reply_chunks.append(text)
                                renderer.feed(text)
                        grounding = cand.get("groundingMetadata", {})
                        for chunk in grounding.get("groundingChunks", []):
                            web = chunk.get("web", {})
                            uri = web.get("uri")
                            title = web.get("title") or uri
                            if uri and uri not in seen_urls:
                                seen_urls.add(uri)
                                sources.append((title, uri))
                renderer.flush()
                if sources:
                    print(f"\n{DIM}Sources:{RESET}")
                    for title, uri in sources[:5]:
                        print(f"  {GRAY}• {title}: {CYAN}{uri}{RESET}")
                full_reply = "".join(reply_chunks)
                history.append({"role": "model", "parts": [{"text": full_reply}]})
                return full_reply

        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            if e.code in (429, 503):
                label = "quota/rate limit (429)" if e.code == 429 else "busy (503)"
                print(f"{YELLOW}[System: {model_name} {label}, switching to backup...]{RESET}")
                continue
            if e.code == 400 and search_enabled and ("google_search" in err_body or "Search" in err_body or "tool" in err_body.lower()):
                print(f"{YELLOW}[System: {model_name} does not support web search, trying next model...]{RESET}")
                continue
            print(f"\n{RED}Error on {model_name}: HTTP {e.code} - {err_body}{RESET}")
            break

        except Exception as e:
            if "503" in str(e) or "429" in str(e):
                print(f"{YELLOW}[System: {model_name} busy/rate-limited, switching to backup...]{RESET}")
                continue
            print(f"\n{RED}Error on {model_name}: {e}{RESET}")
            break

    history.pop()
    if search_enabled:
        print(f"\n{RED}[System: All models failed or hit Web Search quota (429). Try '/search' to turn Web Search OFF, or check ai.dev/rate-limit.]{RESET}")
    else:
        print(f"\n{RED}[System: All models busy or rate-limited. Wait 30 seconds and try again.]{RESET}")
    return None


def clean_project():
    junk_dirs = {"__pycache__", ".pytest_cache", ".mypy_cache", ".gradle"}
    junk_exts = (".pyc", ".pyo", ".tmp", ".bak", ".log")
    found = []

    for root, dirs, files in os.walk("."):
        if ".git" in dirs:
            dirs.remove(".git")
        for d in list(dirs):
            if d in junk_dirs:
                found.append((True, os.path.join(root, d)))
                dirs.remove(d)
        for f in files:
            if f.endswith(junk_exts) or f == ".DS_Store":
                found.append((False, os.path.join(root, f)))

    if not found:
        print(f"{GREEN}[System: Project is already clean — no cache or temp files found.]{RESET}")
        return

    print(f"{BOLD}{YELLOW}Found {len(found)} cleanable item(s):{RESET}")
    for is_dir, path in found:
        tag = "[dir]" if is_dir else "[file]"
        print(f"  {GRAY}{tag}{RESET} {path}")

    confirm = input(f"\n{YELLOW}Delete these items? (y/N): {RESET}").strip().lower()
    if confirm != "y":
        print(f"{DIM}[System: Cleanup cancelled]{RESET}")
        return

    for is_dir, path in found:
        try:
            if is_dir:
                shutil.rmtree(path)
            else:
                os.remove(path)
        except Exception as e:
            print(f"{RED}[System: Failed to remove {path}: {e}]{RESET}")
    print(f"{GREEN}[System: Project cleaned!]{RESET}")


def print_help():
    cmds = [
        ("/search", "Toggle live Google Search grounding ON/OFF"),
        ("/update [topic]", "Sync live date, enable web search, & check latest news"),
        ("/read <file>", "Load a file into conversation context"),
        ("/write <file> [prompt]", "Save last code block (or generate new code) to <file>"),
        ("/optimize <file>", "Optimize <file> for speed and readability"),
        ("/fixsyntax <file>", "Check & fix syntax/compile errors in <file>"),
        ("/rewrite <file> [notes]", "Rewrite <file> cleanly"),
        ("/run <command>", "Run a shell command (with safety flags & confirmation)"),
        ("/copy", "Copy the last code block to clipboard"),
        ("/savechat [file]", "Export conversation history to Markdown"),
        ("/stats", "Show message count & approximate token usage"),
        ("/cleanproject", "Find and remove cache/temp files in this folder"),
        ("/clear", "Reset conversation history"),
        ("/exit", "Quit Gemini CLI"),
        ("/info", "About Me"),
    ]
    print(f"\n{BOLD}{BRIGHT_CYAN}Commands:{RESET}")
    for cmd, desc in cmds:
        print(f"  {BRIGHT_CYAN}{cmd:<26}{RESET} {desc}")

def print_info():
    print(f"\n{BOLD}{BRIGHT_CYAN}Gemini CLI — Info{RESET}")
    print(f"  {CYAN}Author:{RESET}  {BOLD}xMDicy{RESET}")
    print(f"  {CYAN}License:{RESET} {BOLD}MIT{RESET}")
    print(f"  {CYAN}Models:{RESET}  {', '.join(MODELS)}")
    print(f"\n{BOLD}{BRIGHT_CYAN}Donations{RESET}")
    print(f"  {CYAN}BTC: bc1q0vfq6pz40pna2tx62lqaw6j00tfs87e2rhaqnl{RESET}")
    print(f"  {CYAN}LTC: ltc1qry28rjze5hczw38l8rstgfxph9e825w9t2aeaj{RESET}")
    print(f"  {DIM}Tip: Type '/help' for commands or '/info' anytime for credits.{RESET}")

def main():
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        print(f"{RED}[System: Set GEMINI_API_KEY or GOOGLE_API_KEY in your environment first.]{RESET}")
        sys.exit(1)

    history = []
    pending_context = []
    search_enabled = False
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    print(f"{BOLD}{BRIGHT_CYAN}Gemini CLI{RESET} {DIM}(type '/help' for commands, '/exit' to quit, '/info' for Credits And Support)")

    while True:
        msg_count, approx_tokens = get_history_stats(history)
        flags = []
        if search_enabled:
            flags.append("web")
        if msg_count > 0:
            flags.append(f"~{approx_tokens}t")
        badge = f" {CYAN}[{' | '.join(flags)}]{RESET}" if flags else ""

        try:
            user_input = input(f"\n{BOLD}{BRIGHT_CYAN}Gemini{badge}{BOLD}{BRIGHT_CYAN} >{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not user_input:
            continue

        if user_input.lower() in ("/exit", "/quit", "exit", "quit"):
            break

        if user_input == "/help":
            print_help()
            continue

        if user_input == "/clear":
            history.clear()
            pending_context.clear()
            print(f"{DIM}[System: Conversation cleared]{RESET}")
            continue

        if user_input == "/info":
            print_info()
            continue

        if user_input == "/stats":
            print(f"{CYAN}[System: {msg_count} messages (~{approx_tokens} tokens)]{RESET}")
            continue

        if user_input == "/search":
            search_enabled = not search_enabled
            state = f"{GREEN}ON{RESET}" if search_enabled else f"{YELLOW}OFF{RESET}"
            print(f"[System: Web Search is now {state}]")
            continue

        if user_input == "/update" or user_input.startswith("/update "):
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
            search_enabled = True
            topic = user_input[7:].strip()
            print(f"{GREEN}[System: Synced date to {now_str} & enabled Web Search]{RESET}")
            if topic:
                prompt = f"Using live web search for today ({now_str}), give me the latest updates on: {topic}"
                send_prompt(api_key, history, prompt, search_enabled=True, now_str=now_str)
            continue

        if user_input == "/cleanproject":
            clean_project()
            continue

        if user_input == "/run" or user_input.startswith("/run "):
            cmd = user_input[5:].strip()
            if not cmd:
                print(f"{YELLOW}Usage: /run <shell command>{RESET}")
                continue
            run_shell_command(cmd)
            continue

        if user_input == "/copy":
            if not history or history[-1]["role"] != "model":
                print(f"{YELLOW}[System: No AI response to copy]{RESET}")
                continue
            code = extract_last_code_block(history[-1]["parts"][0]["text"])
            if not code:
                print(f"{YELLOW}[System: No code block found in last response]{RESET}")
                continue
            if copy_to_clipboard(code):
                print(f"{GREEN}[System: Last code block copied to clipboard!]{RESET}")
            else:
                print(f"{RED}[System: No clipboard utility found (termux-clipboard-set, pbcopy, wl-copy, xclip, xsel)]{RESET}")
            continue

        if user_input == "/savechat" or user_input.startswith("/savechat "):
            filename = user_input[10:].strip() or f"chat_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
            lines = []
            for msg in history:
                role = "User" if msg["role"] == "user" else "Gemini"
                text = msg["parts"][0]["text"]
                lines.append(f"### {role}\n\n{text}\n")
            write_file_safe(filename, "\n".join(lines))
            continue

        if user_input.startswith("/read "):
            filename = user_input[6:].strip()
            content = read_file_safe(filename)
            if content is not None:
                pending_context.append(f"\n--- Contents of {filename} ---\n{content}\n")
                print(f"{GREEN}[System: Loaded '{filename}' ({len(content.splitlines())} lines) for your next prompt]{RESET}")
            continue

        if user_input.startswith("/write "):
            parts = user_input[7:].strip().split(None, 1)
            if not parts:
                print(f"{YELLOW}Usage: /write <file> [instructions]{RESET}")
                continue
            filename = parts[0]
            if len(parts) == 1:
                if not history or history[-1]["role"] != "model":
                    print(f"{YELLOW}[System: No previous AI response to extract code from. Add instructions: /write {filename} <what to write>]{RESET}")
                    continue
                code = extract_last_code_block(history[-1]["parts"][0]["text"])
                if not code:
                    print(f"{YELLOW}[System: No code block found in the last response.]{RESET}")
                    continue
                write_file_safe(filename, code)
            else:
                prompt = (
                    f"Write the complete file content for `{filename}` according to these instructions: "
                    f"{parts[1]}\nReturn the full code in a single fenced code block."
                )
                reply = send_prompt(api_key, history, prompt, search_enabled=search_enabled, now_str=now_str)
                if reply:
                    code = extract_last_code_block(reply)
                    if code:
                        write_file_safe(filename, code)
            continue

        if user_input.startswith("/optimize "):
            filename = user_input[10:].strip()
            content = read_file_safe(filename)
            if content is not None:
                prompt = (
                    f"Optimize `{filename}` for performance, memory efficiency, and clarity. "
                    f"Explain key improvements briefly and provide the complete updated code in a single fenced code block.\n\n"
                    f"---\n{content}"
                )
                send_prompt(api_key, history, prompt, search_enabled=search_enabled, now_str=now_str)
            continue

        if user_input.startswith("/fixsyntax "):
            filename = user_input[11:].strip()
            content = read_file_safe(filename)
            if content is not None:
                local_err = ""
                if filename.endswith(".py"):
                    try:
                        py_compile.compile(filename, doraise=True)
                    except py_compile.PyCompileError as e:
                        local_err = f"\nLocal compiler error:\n{e}\n"
                prompt = (
                    f"Find and fix all syntax or compile errors in `{filename}`.{local_err}\n"
                    f"List what was broken and provide the fixed complete code in a single fenced code block.\n\n"
                    f"---\n{content}"
                )
                send_prompt(api_key, history, prompt, search_enabled=search_enabled, now_str=now_str)
            continue

        if user_input.startswith("/rewrite "):
            parts = user_input[9:].strip().split(None, 1)
            if not parts:
                print(f"{YELLOW}Usage: /rewrite <file> [instructions]{RESET}")
                continue
            filename = parts[0]
            extra = f" Focus on: {parts[1]}" if len(parts) > 1 else ""
            content = read_file_safe(filename)
            if content is not None:
                prompt = (
                    f"Rewrite `{filename}` cleanly and idiomatically.{extra} "
                    f"Provide the complete rewritten code in a single fenced code block.\n\n"
                    f"---\n{content}"
                )
                send_prompt(api_key, history, prompt, search_enabled=search_enabled, now_str=now_str)
            continue

        # Standard chat prompt with auto file-mention loading + any /read context
        context_files = load_context_files(user_input)
        full_prompt = user_input
        if pending_context:
            full_prompt += "\n\nLoaded files:" + "".join(pending_context)
            pending_context.clear()
        if context_files:
            full_prompt += f"\n\nContext from files in the directory:{context_files}"

        send_prompt(api_key, history, full_prompt, search_enabled=search_enabled, now_str=now_str)


if __name__ == "__main__":
    main()
