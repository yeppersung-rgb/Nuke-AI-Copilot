"""
Nuke AI Copilot — In-Process Nuke Tools
All operations execute on Nuke's main thread via `nuke.executeInMainThreadWithResult`,
scoped strictly to the current Nuke process (zero cross-window interference).
"""

import base64
import contextlib
import io
import json
import os
import re
import tempfile
import threading
import time
import traceback

try:
    import nuke
except ImportError:
    nuke = None

PREVIEW_DIR = os.path.join(tempfile.gettempdir(), "nuke-ai-copilot-previews")


def is_nuke_available():
    return nuke is not None


def _run_in_main_thread(fn, *args, **kwargs):
    """Safely dispatch a callable to Nuke's main GUI thread."""
    if nuke is None:
        raise RuntimeError("当前未运行在 Nuke 环境中。")
    if threading.current_thread() is threading.main_thread():
        return fn(*args, **kwargs)
    return nuke.executeInMainThreadWithResult(lambda: fn(*args, **kwargs))


def get_current_script_info():
    """Return lightweight metadata about the current Nuke script."""
    if nuke is None:
        return {"scriptPath": "", "scriptName": "未连接 Nuke", "nodeCount": 0}

    def _query():
        root = nuke.root()
        path = ""
        try:
            path = root.name()
        except Exception:
            path = ""
        if path == "Root":
            path = ""
        name = os.path.basename(path) if path else "未保存工程 (Untitled)"
        return {
            "scriptPath": path,
            "scriptName": name,
            "nodeCount": len(nuke.allNodes()),
        }

    try:
        return _run_in_main_thread(_query)
    except Exception:
        return {"scriptPath": "", "scriptName": "Untitled", "nodeCount": 0}


TOOL_DEFINITIONS = [
    {
        "name": "scene_overview",
        "description": (
            "Inspect the current Nuke script: script path, frame range, FPS, resolution, "
            "selected nodes, active viewer, and all nodes with their classes, positions, and connections."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_all_nodes": {
                    "type": "boolean",
                    "description": "Whether to return the full node list (default true).",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max number of nodes to return (default 200).",
                },
            },
        },
    },
    {
        "name": "get_node_info",
        "description": (
            "Get detailed knob values, animation/expression state, and input/output connections "
            "for one or more Nuke nodes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Node names to inspect. If omitted, inspects currently selected nodes.",
                },
                "query": {
                    "type": "string",
                    "description": "Optional space-separated filter for knob names (e.g. 'gain gamma mix').",
                },
                "limit": {
                    "type": "integer",
                    "description": "Max knobs per node (default 60).",
                },
            },
        },
    },
    {
        "name": "create_nodes",
        "description": (
            "Create one or more Nuke nodes in a single Undo group, optionally setting knobs, "
            "positions, and input connections."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "nodes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "class": {"type": "string", "description": "Nuke node class (e.g. Grade, Merge2, Blur, Read, Write)."},
                            "name": {"type": "string", "description": "Optional custom node name."},
                            "knobs": {"type": "object", "description": "Dict of knob_name -> value."},
                            "inputs": {
                                "type": "object",
                                "description": "Map of input index (as string '0','1','2') -> source node name.",
                            },
                            "xpos": {"type": "integer"},
                            "ypos": {"type": "integer"},
                        },
                        "required": ["class"],
                    },
                },
                "undo_name": {"type": "string", "description": "Label for the Undo group."},
            },
            "required": ["nodes"],
        },
    },
    {
        "name": "connect_nodes",
        "description": "Connect Nuke node inputs in a single Undo group.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "target": {"type": "string", "description": "Destination node name."},
                            "input_index": {"type": "integer", "description": "Input index (0=B/main, 1=A, 2=mask)."},
                            "source": {"type": "string", "description": "Source node name, or empty string to disconnect."},
                        },
                        "required": ["target", "input_index", "source"],
                    },
                }
            },
            "required": ["connections"],
        },
    },
    {
        "name": "set_knobs",
        "description": (
            "Modify knobs on one or more Nuke nodes in a single Undo group. "
            "Supports values, expressions (prefix with '=' or pass {expression: '...'}), "
            "and keyframes ({keyframes: [[frame, value], ...]})."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "updates": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "node": {"type": "string", "description": "Target node name."},
                            "knobs": {"type": "object", "description": "Dict of knob_name -> value/object."},
                        },
                        "required": ["node", "knobs"],
                    },
                },
                "undo_name": {"type": "string"},
            },
            "required": ["updates"],
        },
    },
    {
        "name": "delete_nodes",
        "description": "Delete one or more Nuke nodes by name in a single Undo group.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "names": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of node names to delete.",
                }
            },
            "required": ["names"],
        },
    },
    {
        "name": "run_python",
        "description": (
            "Execute Python code directly inside this Nuke instance within an Undo group. "
            "If an exception occurs, all node changes in the group are automatically rolled back "
            "and the full traceback is returned. Assign `result = ...` to return structured data."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Python code to execute in Nuke."},
                "undo_name": {"type": "string", "description": "Undo group name."},
            },
            "required": ["code"],
        },
    },
    {
        "name": "render_preview",
        "description": (
            "Render a JPEG preview image from a specified Nuke node (or the active Viewer's input) "
            "at the given frame, without leaving any temporary nodes in the script. "
            "Returns the saved imagePath and visual image content for self-critique."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "node": {"type": "string", "description": "Node name to render. Omit to use active Viewer input or selected node."},
                "frame": {"type": "integer", "description": "Frame number to render. Omit for current frame."},
                "max_width": {"type": "integer", "description": "Max preview width in pixels (default 1280)."},
            },
        },
    },
    {
        "name": "list_plugins",
        "description": (
            "Search available Nuke plugins and Gizmos in the current session. "
            "Supports '|' for OR queries (e.g. 'glow | flare | keyer | denoise')."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search keywords (supports '|' for OR)."},
                "limit": {"type": "integer", "description": "Max results (default 60)."},
            },
        },
    },
]


def _serialize_knob_value(knob):
    try:
        val = knob.value()
        if isinstance(val, (int, float, bool, str)) or val is None:
            return val
        if isinstance(val, (list, tuple)):
            return [x if isinstance(x, (int, float, bool, str)) else str(x) for x in val]
        return str(val)
    except Exception:
        return "<unreadable>"


def _apply_knob_value(node, knob_name, val):
    knob = node.knob(knob_name)
    if knob is None:
        raise KeyError(f"节点 {node.name()} 上不存在 knob '{knob_name}'")

    if isinstance(val, dict):
        if "expression" in val:
            expr = str(val["expression"])
            channel = val.get("channel", -1)
            knob.setExpression(expr, channel)
            return
        if "keyframes" in val:
            knob.setAnimated()
            for kf in val["keyframes"]:
                if isinstance(kf, (list, tuple)) and len(kf) >= 2:
                    frame, kval = kf[0], kf[1]
                    if isinstance(kval, (list, tuple)):
                        for idx, cval in enumerate(kval):
                            knob.setValueAt(float(cval), float(frame), idx)
                    else:
                        knob.setValueAt(float(kval), float(frame))
            return

    if isinstance(val, str) and val.startswith("=") and len(val) > 1:
        knob.setExpression(val[1:])
        return

    if isinstance(val, str) and knob.Class() in ("File_Knob", "EvalString_Knob", "String_Knob", "Enumeration_Knob"):
        knob.setValue(val)
        return

    knob.setValue(val)


def _tool_scene_overview(args):
    include_all = args.get("include_all_nodes", True)
    limit = int(args.get("limit", 200))

    def _do():
        root = nuke.root()
        script_path = root.name()
        if script_path == "Root":
            script_path = ""
        fmt = root.format()
        selected = [n.name() for n in nuke.selectedNodes()]

        viewer_info = None
        try:
            av = nuke.activeViewer()
            if av and av.node():
                vnode = av.node()
                active_idx = av.activeInput()
                inp_node = vnode.input(active_idx) if active_idx is not None else None
                viewer_info = {
                    "viewerNode": vnode.name(),
                    "activeInputIndex": active_idx,
                    "activeInputNode": inp_node.name() if inp_node else None,
                }
        except Exception:
            pass

        nodes_out = []
        if include_all:
            all_nodes = nuke.allNodes()
            for n in all_nodes[:limit]:
                inputs = {}
                for i in range(n.inputs()):
                    inp = n.input(i)
                    if inp is not None:
                        inputs[str(i)] = inp.name()
                item = {
                    "name": n.name(),
                    "class": n.Class(),
                    "xpos": int(n.xpos()),
                    "ypos": int(n.ypos()),
                    "inputs": inputs,
                }
                dk = n.knob("disable")
                if dk is not None and dk.value():
                    item["disabled"] = True
                fk = n.knob("file")
                if fk is not None and fk.value():
                    item["file"] = str(fk.value())
                lk = n.knob("label")
                if lk is not None and lk.value():
                    item["label"] = str(lk.value())
                nodes_out.append(item)

        return {
            "ok": True,
            "pid": os.getpid(),
            "scriptPath": script_path,
            "scriptName": os.path.basename(script_path) if script_path else "Untitled",
            "frameRange": [int(root.firstFrame()), int(root.lastFrame())],
            "currentFrame": int(nuke.frame()),
            "fps": float(root.fps()),
            "format": {
                "name": fmt.name() if fmt else "",
                "width": int(fmt.width()) if fmt else 0,
                "height": int(fmt.height()) if fmt else 0,
            },
            "selectedNodes": selected,
            "activeViewer": viewer_info,
            "totalNodeCount": len(nuke.allNodes()),
            "nodes": nodes_out,
        }

    return _run_in_main_thread(_do)


def _tool_get_node_info(args):
    names = args.get("names") or []
    query = str(args.get("query") or "").strip().lower()
    limit = int(args.get("limit", 60))
    tokens = [t for t in re.split(r"[\s,|]+", query) if t]

    skip_classes = {
        "Tab_Knob", "Text_Knob", "Obsolete_Knob", "Help_Knob",
        "PythonCustomKnob", "PyScript_Knob", "Script_Knob",
    }

    def _do():
        targets = []
        if names:
            for nm in names:
                node = nuke.toNode(nm)
                if node is not None:
                    targets.append(node)
        else:
            targets = list(nuke.selectedNodes())

        if not targets:
            return {"ok": False, "error": "未找到目标节点（请指定 names 或先选中节点）。"}

        result = []
        for node in targets:
            knobs_info = {}
            count = 0
            for kname, knob in node.knobs().items():
                if count >= limit:
                    break
                if knob.Class() in skip_classes:
                    continue
                if tokens and not any(tok in kname.lower() for tok in tokens):
                    continue
                entry = {"value": _serialize_knob_value(knob), "class": knob.Class()}
                try:
                    if knob.hasExpression():
                        entry["expression"] = knob.toScript()
                    elif knob.isAnimated():
                        entry["animated"] = True
                except Exception:
                    pass
                knobs_info[kname] = entry
                count += 1

            inputs = {}
            for i in range(node.inputs()):
                inp = node.input(i)
                if inp is not None:
                    inputs[str(i)] = inp.name()

            result.append({
                "name": node.name(),
                "class": node.Class(),
                "xpos": int(node.xpos()),
                "ypos": int(node.ypos()),
                "inputs": inputs,
                "dependentNodes": [d.name() for d in node.dependent()],
                "knobs": knobs_info,
            })
        return {"ok": True, "nodes": result}

    return _run_in_main_thread(_do)


def _tool_create_nodes(args):
    specs = args.get("nodes") or []
    undo_name = args.get("undo_name") or "Nuke AI Copilot: Create Nodes"
    if not specs:
        return {"ok": False, "error": "nodes 列表不能为空。"}

    def _do():
        undo = nuke.Undo()
        undo.begin(undo_name)
        created = []
        try:
            # First pass: create nodes & set knobs
            created_map = {}
            for spec in specs:
                cls = spec.get("class")
                if not cls:
                    raise ValueError("节点定义缺少 class 字段")
                node = nuke.createNode(cls, inpanel=False)
                if spec.get("name"):
                    node.setName(str(spec["name"]))
                if "xpos" in spec and spec["xpos"] is not None:
                    node.setXpos(int(spec["xpos"]))
                if "ypos" in spec and spec["ypos"] is not None:
                    node.setYpos(int(spec["ypos"]))
                for kname, kval in (spec.get("knobs") or {}).items():
                    _apply_knob_value(node, kname, kval)
                created_map[spec.get("name") or node.name()] = node
                created.append({"name": node.name(), "class": node.Class()})

            # Second pass: connect inputs (allows referencing newly created nodes)
            for idx, spec in enumerate(specs):
                node = nuke.toNode(created[idx]["name"])
                for inp_key, src_name in (spec.get("inputs") or {}).items():
                    inp_idx = int(inp_key)
                    if not src_name:
                        node.setInput(inp_idx, None)
                    else:
                        src_node = created_map.get(src_name) or nuke.toNode(src_name)
                        if src_node is None:
                            raise ValueError(f"找不到输入源节点: {src_name}")
                        node.setInput(inp_idx, src_node)
            undo.end()
            return {"ok": True, "created": created}
        except Exception as exc:
            undo.end()
            try:
                nuke.undo()
            except Exception:
                pass
            return {"ok": False, "error": str(exc), "traceback": traceback.format_exc()}

    return _run_in_main_thread(_do)


def _tool_connect_nodes(args):
    conns = args.get("connections") or []
    if not conns:
        return {"ok": False, "error": "connections 不能为空。"}

    def _do():
        undo = nuke.Undo()
        undo.begin("Nuke AI Copilot: Connect Nodes")
        applied = []
        try:
            for c in conns:
                tgt = nuke.toNode(str(c["target"]))
                if tgt is None:
                    raise ValueError(f"找不到目标节点: {c['target']}")
                idx = int(c["input_index"])
                src_name = str(c.get("source") or "")
                if not src_name:
                    tgt.setInput(idx, None)
                else:
                    src = nuke.toNode(src_name)
                    if src is None:
                        raise ValueError(f"找不到源节点: {src_name}")
                    tgt.setInput(idx, src)
                applied.append({"target": tgt.name(), "input_index": idx, "source": src_name})
            undo.end()
            return {"ok": True, "connections": applied}
        except Exception as exc:
            undo.end()
            try:
                nuke.undo()
            except Exception:
                pass
            return {"ok": False, "error": str(exc)}

    return _run_in_main_thread(_do)


def _tool_set_knobs(args):
    updates = args.get("updates") or []
    undo_name = args.get("undo_name") or "Nuke AI Copilot: Set Knobs"
    if not updates:
        return {"ok": False, "error": "updates 不能为空。"}

    def _do():
        undo = nuke.Undo()
        undo.begin(undo_name)
        applied = []
        try:
            for upd in updates:
                node = nuke.toNode(str(upd["node"]))
                if node is None:
                    raise ValueError(f"找不到节点: {upd['node']}")
                knobs = upd.get("knobs") or {}
                for kname, kval in knobs.items():
                    _apply_knob_value(node, kname, kval)
                applied.append({"node": node.name(), "knobs": list(knobs.keys())})
            undo.end()
            return {"ok": True, "updated": applied}
        except Exception as exc:
            undo.end()
            try:
                nuke.undo()
            except Exception:
                pass
            return {"ok": False, "error": str(exc), "traceback": traceback.format_exc()}

    return _run_in_main_thread(_do)


def _tool_delete_nodes(args):
    names = args.get("names") or []
    if not names:
        return {"ok": False, "error": "names 不能为空。"}

    def _do():
        undo = nuke.Undo()
        undo.begin("Nuke AI Copilot: Delete Nodes")
        deleted = []
        missing = []
        try:
            for nm in names:
                node = nuke.toNode(str(nm))
                if node is None:
                    missing.append(nm)
                else:
                    nuke.delete(node)
                    deleted.append(nm)
            undo.end()
            return {"ok": True, "deleted": deleted, "missing": missing}
        except Exception as exc:
            undo.end()
            try:
                nuke.undo()
            except Exception:
                pass
            return {"ok": False, "error": str(exc)}

    return _run_in_main_thread(_do)


def _tool_run_python(args):
    code = str(args.get("code") or "")
    undo_name = args.get("undo_name") or "Nuke AI Copilot: Run Python"
    if not code.strip():
        return {"ok": False, "error": "code 不能为空。"}

    def _do():
        undo = nuke.Undo()
        undo.begin(undo_name)
        stdout_buf = io.StringIO()
        ns = {"nuke": nuke, "result": None}
        try:
            with contextlib.redirect_stdout(stdout_buf):
                exec(compile(code, "<nuke_ai_copilot>", "exec"), ns, ns)
            undo.end()
            res_val = ns.get("result")
            try:
                json.dumps(res_val)
            except Exception:
                res_val = str(res_val)
            return {
                "ok": True,
                "stdout": stdout_buf.getvalue()[:4000],
                "result": res_val,
            }
        except Exception as exc:
            undo.end()
            try:
                nuke.undo()
            except Exception:
                pass
            return {
                "ok": False,
                "rolledBack": True,
                "error": str(exc),
                "stdout": stdout_buf.getvalue()[:2000],
                "traceback": traceback.format_exc(),
            }

    return _run_in_main_thread(_do)


def _tool_render_preview(args):
    node_name = str(args.get("node") or "").strip()
    frame = args.get("frame")
    max_width = int(args.get("max_width", 1280))

    def _do():
        target = nuke.toNode(node_name) if node_name else None
        if target is None:
            try:
                av = nuke.activeViewer()
                if av and av.node():
                    aidx = av.activeInput()
                    if aidx is not None:
                        target = av.node().input(aidx)
            except Exception:
                pass
        if target is None:
            sel = nuke.selectedNodes()
            if sel:
                target = sel[0]
        if target is None:
            return {"ok": False, "error": "未找到可渲染预览的节点（请指定 node 或连接 Viewer）。"}

        render_frame = int(frame) if frame is not None else int(nuke.frame())
        os.makedirs(PREVIEW_DIR, exist_ok=True)
        out_path = os.path.join(
            PREVIEW_DIR,
            f"preview_pid{os.getpid()}_f{render_frame}_{int(time.time() * 1000)}.jpg",
        ).replace("\\", "/")

        temp_nodes = []
        try:
            src = target
            w = target.width()
            if w and w > max_width:
                reformat = nuke.nodes.Reformat(
                    type="scale",
                    scale=float(max_width) / float(w),
                )
                reformat.setInput(0, src)
                temp_nodes.append(reformat)
                src = reformat

            write = nuke.nodes.Write(file=out_path, file_type="jpeg")
            if write.knob("_jpeg_quality"):
                write["_jpeg_quality"].setValue(0.85)
            write.setInput(0, src)
            temp_nodes.append(write)

            nuke.execute(write, render_frame, render_frame)
        finally:
            for tn in reversed(temp_nodes):
                try:
                    nuke.delete(tn)
                except Exception:
                    pass

        if not os.path.isfile(out_path):
            return {"ok": False, "error": "预览图渲染失败，未生成输出文件。"}

        with open(out_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")

        return {
            "ok": True,
            "node": target.name(),
            "frame": render_frame,
            "imagePath": out_path,
            "_image": {"mimeType": "image/jpeg", "base64": b64},
        }

    return _run_in_main_thread(_do)


def _tool_list_plugins(args):
    query = str(args.get("query") or "").strip().lower()
    limit = int(args.get("limit", 60))

    def _do():
        try:
            all_plugs = sorted(set(nuke.plugins(nuke.ALL)))
        except Exception:
            all_plugs = []
        names = []
        for p in all_plugs:
            base = os.path.splitext(os.path.basename(p))[0]
            if base and base not in names:
                names.append(base)

        if query:
            or_groups = [g.strip() for g in query.split("|") if g.strip()]
            matched = []
            for nm in names:
                low = nm.lower()
                if any(all(tok in low for tok in grp.split()) for grp in or_groups):
                    matched.append(nm)
            names = matched

        return {"ok": True, "count": len(names), "plugins": names[:limit]}

    return _run_in_main_thread(_do)


TOOL_HANDLERS = {
    "scene_overview": _tool_scene_overview,
    "get_node_info": _tool_get_node_info,
    "create_nodes": _tool_create_nodes,
    "connect_nodes": _tool_connect_nodes,
    "set_knobs": _tool_set_knobs,
    "delete_nodes": _tool_delete_nodes,
    "run_python": _tool_run_python,
    "render_preview": _tool_render_preview,
    "list_plugins": _tool_list_plugins,
}


def execute_tool(name, args=None):
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return {"ok": False, "error": f"未知工具: {name}"}
    try:
        return handler(args or {})
    except Exception as exc:
        return {"ok": False, "error": str(exc), "traceback": traceback.format_exc()}
