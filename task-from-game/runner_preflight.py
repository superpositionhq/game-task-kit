"""Offline runner policy shared by buyer audit and Lab export."""
import json
from pathlib import Path

# Kit policy covers baked image capabilities, independent of Lab project overrides and live deployment.
MATRIX = json.loads(Path(__file__).with_name("runner_matrix.json").read_text(encoding="utf-8"))
OPTIONS = ", ".join(
    f"{r['profile']} {r['version']} {r['os']} {'/'.join(r['targets'])} ({r['status']})"
    for r in MATRIX["runners"]
)


def runner_environment(profile, version, target, env):
    """Resolve only published selectors. A family does not authorize arbitrary patch pins."""
    os = env.get("os")
    if not any(r["status"] == "ready" and r.get("family") and r["profile"] == profile and r["os"] == os
               and r["version"] == version and target in r["targets"] for r in MATRIX["runners"]):
        raise ValueError(f"Unsupported runner {profile} {version} {os} {target}. Options: {OPTIONS}")
    host = MATRIX["hosts"][os]
    result = dict(os=os, network_mode="no-network", gpus=1)
    count = env.get("gpus", 1)
    types = env.get("gpu_types", host["gpu_types"])
    if (type(count) is not int or count != 1
            or not isinstance(types, list) or not types or any(t not in host["gpu_types"] for t in types)):
        raise ValueError(f"{os} requires gpus = 1 and gpu_types from {host['gpu_types']}")
    if "gpu_types" in env:
        result["gpu_types"] = types
    for key in ("cpus", "memory_mb", "storage_mb"):
        value = env.get(key)
        if type(value) is not int or not 1 <= value <= host[key]:
            raise ValueError(f"{os} {key} must be an integer from 1 to {host[key]}")
        result[key] = value
    return result


def check_environment_file(rel, path):
    name = rel.casefold()
    if not name.startswith("environment/") or name.startswith("environment/inputs/"):
        return
    # Historical buyer placeholder. No RUN, COPY, build args or alternate base.
    if name == "environment/dockerfile" and path.stat().st_size <= 256:
        lines = path.read_bytes().strip().splitlines()
        if lines in ([b"FROM scratch"], [b"FROM scratch", b"WORKDIR /workspace"]):
            return
    raise ValueError(f"{rel}: baked runner only. Put task files and small dependencies in environment/inputs/")


def check_projects(files, configured, override):
    engine = override if override is not None else configured
    versions = (engine, engine.rsplit(".", 1)[0])
    unbound = None
    matching_solution = False
    for name, path in files:
        if not name.lower().endswith(".uproject"):
            continue
        project = json.loads(path.read_text(encoding="utf-8-sig"))
        association = project.get("EngineAssociation") if isinstance(project, dict) else None
        if association == "" and name.rsplit("/", 1)[0] in (
                "environment/inputs/assets/starter", "environment/inputs/project"):
            unbound = name
            continue
        if association not in versions:
            raise ValueError(f"engine mismatch {name}. Expected {engine} or {versions[1]}")
        if name.startswith("solution/"):
            matching_solution = True
    if unbound and not (override and matching_solution and configured.split(".")[:2] == engine.split(".")[:2]):
        raise ValueError(f"unbound starter requires --ue-version and matching solution: {unbound}")


def frozen_tools():
    """Historical declarations are data for static review, never permission to run a command."""
    return [dict(name=name, transport="stdio", command=rf"C:\ProgramData\AgentRemotes\mcp\{name}\launch.cmd", args=[])
            for name in ("unreal", "node-repl")]


def buyer_environment(source, override=None, *, preserve_grader=False):
    """The buyer launcher and grader in this kit require Windows UE5."""
    meta = source["metadata"]
    env = source.get("environment")
    verifier = source.get("verifier", {})
    runtime = meta.get("game_runtime", {})
    if not all(isinstance(t, dict) for t in (env, verifier, runtime, source.get("agent", {}))):
        raise ValueError("Expected environment, agent, verifier and game_runtime tables")
    other = verifier.get("environment", {})
    if not isinstance(other, dict):
        raise ValueError("Expected verifier.environment table")
    version = meta.get("ue_version")
    if override is not None:
        if not isinstance(override, str) or version not in (override, override.rpartition(".")[0]):
            raise ValueError(f"engine mismatch with --ue-version. Options: {OPTIONS}")
        version = override
    if meta.get("category") != "unreal-engine":
        raise ValueError(f"Windows buyer requires unreal-engine. Options: {OPTIONS}")

    # No image or setup control may be hidden in a nested table, including metadata.lab.
    def check_controls(table):
        if isinstance(table, list):
            for item in table:
                check_controls(item)
            return
        if not isinstance(table, dict):
            return
        for key, value in table.items():
            if key == "docker_image" and (table is env or table is other) and value == "scratch":
                continue
            if (key in {"image", "image_family", "image_override", "patch_images", "dockerfile", "build", "tools",
                        "required_tools", "toolchain", "packages", "setup_script", "dependencies"}
                    or key.endswith(("_image", "_image_family", "_image_override"))):
                raise ValueError(f"{key} unavailable on baked runners. Options: {OPTIONS}")
            check_controls(value)

    check_controls(source)
    for table in (source, meta, runtime, source.get("agent", {}), verifier, env, other):
        for key, expected in dict(profile="ue5", engine="ue5", engine_version=version,
                                  os="windows", target_platform="pc").items():
            if key in table and table[key] != expected:
                raise ValueError(f"Windows UE5 buyer requires {key}={expected}. Options: {OPTIONS}")
        if table is not env and table is not other:
            misplaced = table.keys() & {"gpu", "gpus", "gpu_types", "gpu_type", "cpus", "memory_mb", "storage_mb"}
            if misplaced:
                raise ValueError(f"Declare {sorted(misplaced)} in [environment] using gpus and gpu_types")
    if "environment" in source.get("agent", {}):
        raise ValueError("Use [environment] for the agent on baked runners")
    for table in (env, other):
        extra = table.keys() - {"os", "gpus", "gpu_types", "cpus", "memory_mb", "storage_mb", "workdir",
                                "network_mode", "docker_image", "target_platform"}
        if table is env and preserve_grader and "mcp_servers" in extra:
            if table["mcp_servers"] != frozen_tools():
                raise ValueError("Unsupported frozen MCP declaration")
            extra.remove("mcp_servers")
        if extra:
            raise ValueError(f"Unsupported environment keys {sorted(extra)}. Use gpus and gpu_types for GPU requests")
        if table.get("workdir", "/workspace") != "/workspace" or table.get("network_mode", "no-network") != "no-network":
            raise ValueError("Baked runners require /workspace and no-network")

    def resolve(settings):
        # Frozen buyers sometimes recorded nominal host RAM including the Windows reserve.
        memory = settings.get("memory_mb")
        if preserve_grader and type(memory) is int and memory == 65536:
            settings["memory_mb"] = MATRIX["hosts"]["windows"]["memory_mb"]
        return runner_environment("ue5", version, "pc", settings)

    result = resolve({"os": "windows", **env})
    if other and resolve({"os": "windows", **env, **other}) != result:
        raise ValueError("verifier.environment must match the shared buyer environment")
    return result
