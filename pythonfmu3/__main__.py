import argparse

from pythonfmu3 import builder, deploy
from ._version import __version__


def cli_main():
    parser = argparse.ArgumentParser(prog="pythonfmu")

    parser.add_argument("-V", "--version", action="version", version=__version__)

    def default_execution(**kwargs):
        print("A subcommand must be provided.\n")
        parser.print_help()

    parser.set_defaults(execute=default_execution)

    subparsers = parser.add_subparsers(
        title="Subcommands", description="Call `pythonfmu _command_ -h` to get more help."
    )

    build_parser = subparsers.add_parser(
        "build",
        description="Build an FMU from a Python script.",
        help="Build an FMU from a Python script."
    )
    builder.create_command_parser(build_parser)

    deploy_parser = subparsers.add_parser(
        "deploy",
        description="""Deploy a Python FMU.

        The command will look in the `resources` folder for one of the following files:
        `requirements.txt` or `environment.yml`.

        If you specify a environment file but no package manager, `conda` will be selected
        for `.yaml` and `.yml` otherwise `pip` will be used.

        The tool assume the Python environment in which the FMU should be executed
        is the current one.
        """,
        help="Install Python FMU dependencies."
    )
    deploy.create_command_parser(deploy_parser)

    studio_parser = subparsers.add_parser(
        "studio",
        description="Open PythonFMU3 Studio, a local web app to edit, check, simulate, build and inspect FMUs.",
        help="Open the PythonFMU3 Studio web app."
    )
    from .studio.server import create_command_parser as create_studio_parser
    create_studio_parser(studio_parser)

    mcp_parser = subparsers.add_parser(
        "mcp",
        description="Run PythonFMU3 as an MCP server (over stdio) so AI agents can write, check, "
                    "simulate and build FMUs. "
                    'Needs: pip install "pythonfmu3[mcp]"',
        help="Run the MCP server for AI agents."
    )
    from .mcp_server import create_command_parser as create_mcp_parser
    create_mcp_parser(mcp_parser)

    migrate_parser = subparsers.add_parser(
        "migrate",
        description="Rewrite a model's register_variable calls as class-level declarations "
                    "(Input, Output, Parameter, ...). The new model's interface is checked against the old "
                    "one before anything is written; variables that can't move safely stay as they are.",
        help="Move a model's variables to class-level declarations."
    )
    from .migrate import create_command_parser as create_migrate_parser
    create_migrate_parser(migrate_parser)

    options = vars(parser.parse_args())
    execute = options.pop("execute")
    execute(**options)


if __name__ == "__main__":
    cli_main()
