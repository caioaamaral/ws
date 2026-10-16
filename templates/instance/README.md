# {{name}}

`{{name}}` is an instance of `ws`: the folder that holds a set of workspaces, and a git repository for what belongs
to that set and to none of them (its config, rules, tools, templates). Each workspace is a repository of its own,
listed in `.ws/config`; the packages inside a workspace have theirs.

## Set it up

On a new machine, from a clone of the tool `ws`:

```sh
ws/bin/ws bootstrap <this repository's url> {{path}}
```

installs `ws` for the machine, clones this repository, then every workspace it lists, and prepares each one: its
upstream, its links and its VS Code file. It prints what is left to run by hand (a workspace's build, the tools
it needs).

## Work in it

```sh
ws ls                          # the workspaces
ws -C {{name}} status          # what is not committed or not pushed, in this repository and every workspace's
ws workspace new <name> --kind <kind> [--group <group>]   # a new workspace, listed here
ws -C {{name}} claude list     # the instance's own sessions
```

## Sessions stay on the machine

A clone of this repository on another machine has the documents and the rules, none of the sessions: Claude Code
keeps a session's transcript and memory in `~/.claude/projects/`, outside every repository. On a new machine,
`ws claude refresh` makes the entrypoints again from the workspaces' files.
