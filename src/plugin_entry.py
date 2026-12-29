"""The bundled Codex plugin is started by its manifest, without TOML registration."""

import sys

from studio import Router


class PluginSettings:
    @staticmethod
    def status():
        return "plugin"


def main(args):
    if args != ["--serve"]:
        return 2
    Router(settings=PluginSettings()).serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
