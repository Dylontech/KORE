"""Convert Kore's 3D model for the panel's Avatar3D.qml.

Usage: python tools/avatar3d.py 3D/kore_avatar.html
Accepts the HTML viewer with the embedded model, or a .vrm or .glb file.
Needs the packages qt6-quick3d and assimp.
"""
import base64
import gzip
import html
import json
import re
import shutil
import struct
import subprocess
import sys
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory

OUTPUT = Path(__file__).resolve().parents[1] / "ui/quickshell/avatar3d"


def read_model(path):
    data = path.read_bytes()
    if path.suffix == ".html":
        embedded = re.search(rb'<script id="vrm"[^>]*>([^<]+)</script>', data)
        if not embedded:
            sys.exit(f"{path} no contiene un modelo VRM.")
        data = base64.b64decode(embedded[1])
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
    if data[:4] != b"glTF":
        sys.exit(f"{path} no es un modelo VRM o GLB.")
    return data


def read_gltf(data):
    size = struct.unpack("<I", data[12:16])[0]
    return json.loads(data[20:20 + size])


def with_unique_materials(data):
    """Different materials can share a name, and Toon.js finds them by it."""
    size = struct.unpack("<I", data[12:16])[0]
    gltf, seen = read_gltf(data), set()
    for index, material in enumerate(gltf["materials"]):
        if material["name"] in seen:
            material["name"] += f" {index}"
        seen.add(material["name"])
    text = json.dumps(gltf).encode()
    text += b" " * (-len(text) % 4)
    rest = data[20 + size:]
    return data[:8] + struct.pack("<II", 20 + len(text) + len(rest), len(text)) + b"JSON" + text + rest


def outfits(gltf, page=b""):
    """Return the clothes of the model: nodes named Outfit_*. The HTML viewer has their names
    and which hand carries a bag, so it does not gesture."""
    names = {key.decode(): name.decode() for key, name in re.findall(rb'<button data-o="(\w+)"[^>]*>([^<]+)<', page)}
    hands = {key.decode(): hand.decode() for key, hand in re.findall(rb'(\w+):\{hold:"(left|right)"\}', page)}
    found = [node["name"].removeprefix("Outfit_") for node in gltf["nodes"] if node.get("name", "").startswith("Outfit_")]
    return [{"id": key, "name": html.unescape(names.get(key, key.capitalize())),
             "hold": {"left": "L", "right": "R"}.get(hands.get(key), "")} for key in found]


def toon_materials(gltf):
    """Return the anime shading that balsam drops. The eyes and mouth stay without shadows."""
    materials = {}
    for material in gltf["materials"]:
        toon = material.get("extensions", {}).get("VRMC_materials_mtoon")
        if not toon or "_FACE" in material["name"] or "_EYE" in material["name"]:
            continue
        outlined = toon.get("outlineWidthMode", "none") != "none"
        materials[material["name"]] = {
            "base": material["pbrMetallicRoughness"].get("baseColorFactor", [1, 1, 1, 1])[:3],
            "shade": toon.get("shadeColorFactor", [0, 0, 0]),
            "shine": material.get("emissiveFactor", [0, 0, 0]),
            "shift": toon.get("shadingShiftFactor", 0),
            "toony": toon.get("shadingToonyFactor", 0.9),
            "cutoff": material.get("alphaCutoff", 0.5) if material.get("alphaMode") == "MASK" else 0,
            "outline": toon.get("outlineWidthFactor", 0) if outlined else 0,
            "line": toon.get("outlineColorFactor", [0, 0, 0]),
        }
    return materials


def hair_springs(gltf):
    """Return the hair physics; the skirt is outside the panel's view."""
    nodes = gltf["nodes"]
    physics = gltf.get("extensions", {}).get("VRMC_springBone", {})
    chains, used = [], set()
    for spring in physics.get("springs", []):
        if spring.get("name") != "Hair":
            continue
        joints = spring["joints"]
        used.update(index for group in spring.get("colliderGroups", [])
                    for index in physics["colliderGroups"][group]["colliders"])
        chains.append([{
            "name": nodes[joint["node"]]["name"],
            "position": nodes[joint["node"]].get("translation", [0, 0, 0]),
            "rotation": nodes[joint["node"]].get("rotation", [0, 0, 0, 1]),
            "tail": nodes[child["node"]].get("translation", [0, 0, 0]),
            "stiffness": joint.get("stiffness", 1),
            "drag": joint.get("dragForce", 0.5),
            "gravity": [axis * joint.get("gravityPower", 0) for axis in joint.get("gravityDir", [0, -1, 0])],
            "radius": joint.get("hitRadius", 0),
        } for joint, child in pairwise(joints)])
    # VRoid Studio only exports spheres.
    spheres = [{"name": nodes[item["node"]]["name"], **item["shape"]["sphere"]}
               for index, item in enumerate(physics.get("colliders", []))
               if index in used and "sphere" in item["shape"]]
    return {"chains": chains, "spheres": spheres}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path = Path(sys.argv[1])
    model = with_unique_materials(read_model(path))
    page = path.read_bytes() if path.suffix == ".html" else b""
    balsam = shutil.which("balsam") or shutil.which("balsam", path="/usr/lib/qt6/bin")
    if not balsam:
        sys.exit("Falta balsam: instala qt6-quick3d y assimp.")
    with TemporaryDirectory() as temp:
        source, result = Path(temp, "kore.glb"), Path(temp, "out")
        source.write_bytes(model)
        # The file name becomes the QML type: Kore.
        run = subprocess.run([balsam, "-o", result, source], capture_output=True, text=True, check=False)
        if not (result / "Kore.qml").is_file():
            sys.exit(f"balsam no pudo convertir el modelo (¿falta assimp?):\n{run.stdout}{run.stderr}")
        gltf = read_gltf(model)
        (result / "Hair.js").write_text(f".pragma library\nvar springs = {json.dumps(hair_springs(gltf))};\n")
        (result / "Toon.js").write_text(f".pragma library\nvar materials = {json.dumps(toon_materials(gltf))};\n")
        (result / "Outfits.js").write_text(f".pragma library\nvar list = {json.dumps(outfits(gltf, page))};\n")
        shutil.rmtree(OUTPUT, ignore_errors=True)
        shutil.copytree(result, OUTPUT)
    print(f"Modelo listo en {OUTPUT}")


if __name__ == "__main__":
    main()
