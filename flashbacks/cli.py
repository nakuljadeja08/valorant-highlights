"""The `flashbacks` command.

    flashbacks                    open the homepage in your browser
    flashbacks check              what this computer can do (ffmpeg, encoder, HDR)
    flashbacks analyze CLIPS      find your kills in every clip
    flashbacks label              name each kill's weapon, agent and badge
    flashbacks plays --clips ..   group kills into scored plays
    flashbacks select --clips ..  pick the plays for each montage
    flashbacks render --clips ..  render the montages
    flashbacks publish            titles, chapters and thumbnails to upload with

Add --help after any command for its options.
"""
import argparse
import importlib
import sys

from . import __version__

COMMANDS = {
    "app": ("flashbacks.app.__main__", "open the homepage in your browser (the default)"),
    "check": ("flashbacks.media", "what this computer can do (ffmpeg, encoder, HDR)"),
    "analyze": ("flashbacks.batch", "find your kills in every clip"),
    "label": ("flashbacks.labels", "name each kill's weapon, agent and badge"),
    "plays": ("flashbacks.plays", "group kills into scored plays"),
    "select": ("flashbacks.select", "pick the plays for each montage"),
    "render": ("flashbacks.render", "render the montages"),
    "publish": ("flashbacks.publish", "titles, chapters and thumbnails to upload with"),
}


def usage() -> str:
    width = max(map(len, COMMANDS))
    lines = [f"Flashbacks {__version__}: turn your VALORANT clips into montages.", "",
             "usage: flashbacks [command] [options]", "", "commands:"]
    lines += [f"  {name:<{width}}  {text}" for name, (_, text) in COMMANDS.items()]
    lines += ["", "With no command, Flashbacks opens in your browser.",
              "Add --help after a command for its options."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("-h", "--help", "help"):
        print(usage())
        return 0
    if argv and argv[0] in ("-V", "--version"):
        print(f"flashbacks {__version__}")
        return 0
    # no command, or only options (--port 9000, --no-browser): the homepage
    cmd = argv[0] if argv and not argv[0].startswith("-") else "app"
    rest = argv[1:] if argv and argv[0] == cmd else argv
    if cmd not in COMMANDS:
        print(f"flashbacks: unknown command {cmd!r}\n\n{usage()}", file=sys.stderr)
        return 2
    module = importlib.import_module(COMMANDS[cmd][0])
    # Each stage parses sys.argv itself. Name it "flashbacks <cmd>" in its
    # --help: Python 3.14's argparse would otherwise say "python.exe ...".
    sys.argv = [f"flashbacks {cmd}", *rest]
    init = argparse.ArgumentParser.__init__

    def named(self, *args, prog=None, **kwargs):
        init(self, *args, prog=prog or f"flashbacks {cmd}", **kwargs)

    argparse.ArgumentParser.__init__ = named
    try:
        return module.main() or 0
    finally:
        argparse.ArgumentParser.__init__ = init


if __name__ == "__main__":
    sys.exit(main())
