"""Pack the extension as the .vsix file that «code --install-extension» reads. Needs nothing else."""
import json
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

FOLDER = Path(__file__).resolve().parent / "extension"


def pack(target: Path) -> None:
    data = json.loads((FOLDER / "package.json").read_text())
    manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="es" Id={quoteattr(data["name"])} Version={quoteattr(data["version"])} Publisher={quoteattr(data["publisher"])}/>
    <DisplayName>{data["displayName"]}</DisplayName>
    <Description xml:space="preserve">{data["description"]}</Description>
    <Properties><Property Id="Microsoft.VisualStudio.Code.Engine" Value={quoteattr(data["engines"]["vscode"])}/></Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets>
</PackageManifest>
"""
    types = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension=".json" ContentType="application/json"/>\
<Default Extension=".js" ContentType="application/javascript"/><Default Extension=".vsixmanifest" ContentType="text/xml"/></Types>
"""
    with ZipFile(target, "w", ZIP_DEFLATED) as file:
        file.writestr("extension.vsixmanifest", manifest)
        file.writestr("[Content_Types].xml", types)
        for name in ("package.json", "extension.js"):
            file.write(FOLDER / name, f"extension/{name}")


if __name__ == "__main__":
    pack(Path(sys.argv[1]))
