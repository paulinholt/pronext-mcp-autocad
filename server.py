"""Servidor MCP Pronext para desenhos do AutoCAD."""
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

import ezdxf
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator


mcp = MCPServer("pronext-mcp-autocad", version="1.0.0")
Point = tuple[FiniteFloat, FiniteFloat]
Positive = Annotated[FiniteFloat, Field(gt=0)]
desktop_lock = threading.Lock()


class Entity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    camada: str = Field(default="0", min_length=1, max_length=255)


class Linha(Entity):
    tipo: Literal["linha"]
    inicio: Point
    fim: Point

    @model_validator(mode="after")
    def comprimento_positivo(self):
        if self.inicio == self.fim:
            raise ValueError("Os extremos da linha coincidem.")
        return self


class Circulo(Entity):
    tipo: Literal["circulo"]
    centro: Point
    raio: Positive


class Texto(Entity):
    tipo: Literal["texto"]
    posicao: Point
    conteudo: str = Field(min_length=1, max_length=2048, pattern=r"^[^\r\n]+$")
    altura: Positive


class Polilinha(Entity):
    tipo: Literal["polilinha"]
    pontos: list[Point] = Field(min_length=2, max_length=10000)
    fechada: bool = False


Item = Annotated[Linha | Circulo | Texto | Polilinha, Field(discriminator="tipo")]
Itens = Annotated[list[Item], Field(min_length=1, max_length=10000)]


def drawing_path(raw, extensions, *, new=False):
    path = Path(raw).expanduser()
    if not path.is_absolute() or path.suffix.lower() not in extensions:
        raise ValueError(f"Informe caminho absoluto com extensão {', '.join(extensions)}.")
    if new:
        if path.exists():
            raise ToolError(f"Destino já existe: {path}")
        if not path.parent.is_dir():
            raise FileNotFoundError(f"Pasta de destino inexistente: {path.parent}")
    elif not path.is_file():
        raise FileNotFoundError(path)
    return path


def core_console():
    override = os.getenv("PRONEXT_ACCORECONSOLE")
    if override:
        candidate = Path(override)
        return candidate if candidate.is_file() else None
    base = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Autodesk"
    return next(iter(sorted(base.glob("AutoCAD 20??/accoreconsole.exe"), reverse=True)), None)


def convert(source, suffix, work):
    exe = core_console()
    if not exe:
        raise RuntimeError("Instale o AutoCAD ou configure PRONEXT_ACCORECONSOLE.")
    copy = work / ("entrada" + source.suffix.lower())
    shutil.copyfile(source, copy)
    output = work / ("resultado" + suffix)
    script = work / "converter.scr"
    options = "_DXF\n16\n" if suffix == ".dxf" else "_2018\n"
    script.write_text(f'_.SAVEAS\n{options}"{output}"\n_.QUIT\n', encoding="utf-8")
    proc = subprocess.run([str(exe), "/i", str(copy), "/s", str(script), "/l", "en-US"],
                          cwd=tempfile.gettempdir(), capture_output=True, timeout=120,
                          env={**os.environ, "TMP": tempfile.gettempdir(), "TEMP": tempfile.gettempdir()},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode or not output.is_file() or output.stat().st_size < 6:
        detail = proc.stdout.decode("utf-16-le", errors="replace").replace("\x00", "")[-1000:]
        raise ToolError(f"Core Console falhou ({proc.returncode}). {detail}")
    if suffix == ".dwg":
        with output.open("rb") as stream:
            if stream.read(6) != b"AC1032":
                raise ValueError("Cabeçalho DWG 2018 inválido.")
    else:
        ezdxf.readfile(output)
    return output


def publish(source, dest):
    # Move atômico no mesmo volume. A publicação deve falhar se outra chamada ocupar o destino.
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=dest.suffix, delete=False) as handle:
        stage = Path(handle.name)
    try:
        shutil.copyfile(source, stage)
        if os.name == "nt":
            stage.rename(dest)
        else:
            os.link(stage, dest)
    finally:
        stage.unlink(missing_ok=True)


def write_entities(doc, items, dest):
    space = doc.modelspace()
    handles = []
    for item in items:
        if not doc.layers.has_entry(item.camada):
            doc.layers.add(item.camada)
        attrs = {"layer": item.camada}
        if isinstance(item, Linha):
            entity = space.add_line(item.inicio, item.fim, dxfattribs=attrs)
        elif isinstance(item, Circulo):
            entity = space.add_circle(item.centro, item.raio, dxfattribs=attrs)
        elif isinstance(item, Polilinha):
            entity = space.add_lwpolyline(item.pontos, close=item.fechada, dxfattribs=attrs)
        else:
            entity = space.add_text(item.conteudo, height=item.altura,
                                    dxfattribs={**attrs, "insert": item.posicao})
        handles.append(entity.dxf.handle)
    with tempfile.TemporaryDirectory() as tmp:
        result = Path(tmp) / "resultado.dxf"
        doc.saveas(result)
        reopened = ezdxf.readfile(result)
        if any(handle not in reopened.entitydb for handle in handles):
            raise RuntimeError("Falha na releitura das entidades gravadas.")
        publish(result, dest)
    return {"arquivo": str(dest), "adicionadas": len(handles), "handles": handles}


@mcp.tool(structured_output=True)
def criar_dxf(destino: str, entidades: Itens) -> dict[str, object]:
    """Cria um DXF R2018 em milímetros com entidades XY no model space."""
    dest = drawing_path(destino, [".dxf"], new=True)
    doc = ezdxf.new("R2018", units=ezdxf.units.MM)
    return write_entities(doc, entidades, dest)


@mcp.tool(structured_output=True)
def acrescentar_dxf(origem: str, destino: str, entidades: Itens) -> dict[str, object]:
    """Acrescenta entidades ao model space de um DXF e salva em outro arquivo."""
    source = drawing_path(origem, [".dxf"])
    dest = drawing_path(destino, [".dxf"], new=True)
    return write_entities(ezdxf.readfile(source), entidades, dest)


@mcp.tool(structured_output=True)
def converter_desenho(origem: str, destino: str) -> dict[str, object]:
    """Converte DXF para DWG 2018 ou DWG para DXF pelo AutoCAD Core Console."""
    source = drawing_path(origem, [".dwg", ".dxf"])
    suffix = ".dwg" if source.suffix.lower() == ".dxf" else ".dxf"
    dest = drawing_path(destino, [suffix], new=True)
    with tempfile.TemporaryDirectory() as tmp:
        publish(convert(source, suffix, Path(tmp)), dest)
    return {"arquivo": str(dest), "bytes": dest.stat().st_size}


@mcp.tool(structured_output=True)
def inspecionar_desenho(arquivo: str, camada: str | None = None,
                       limite: Annotated[int, Field(ge=1, le=1000)] = 50,
                       inicio: Annotated[int, Field(ge=0)] = 0) -> dict[str, object]:
    """Lista camadas e pagina entidades do model space. DWG requer Core Console."""
    source = drawing_path(arquivo, [".dwg", ".dxf"])
    with tempfile.TemporaryDirectory() as tmp:
        file = convert(source, ".dxf", Path(tmp)) if source.suffix.lower() == ".dwg" else source
        doc = ezdxf.readfile(file)
    counts = Counter()
    page = []
    total = 0
    for ent in doc.modelspace():
        layer = ent.dxf.get("layer", "0")
        if camada is not None and layer.casefold() != camada.casefold():
            continue
        kind = ent.dxftype()
        counts[kind] += 1
        if inicio <= total < inicio + limite:
            item = {"tipo": kind, "handle": ent.dxf.handle, "camada": layer}
            if kind == "LINE":
                item.update(inicio=list(ent.dxf.start), fim=list(ent.dxf.end))
            elif kind == "CIRCLE":
                item.update(centro=list(ent.dxf.center), raio=ent.dxf.radius)
            elif kind == "TEXT":
                item.update(conteudo=ent.dxf.text, posicao=list(ent.dxf.insert), altura=ent.dxf.height)
            elif kind == "LWPOLYLINE":
                item.update(vertices=len(ent), fechada=ent.closed)
            page.append(item)
        total += 1
    return {"arquivo": str(source), "unidade_insunits": doc.units, "camadas": [l.dxf.name for l in doc.layers],
            "total_filtrado": total, "por_tipo": dict(counts), "entidades": page}


def desktop_status():
    if os.name != "nt":
        return {"conectado": False, "motivo": "COM requer Windows."}
    import pythoncom
    from win32com.client import GetActiveObject
    pythoncom.CoInitialize()
    try:
        app = GetActiveObject("AutoCAD.Application")
        return {"conectado": True, "versao": str(app.Version),
                "documentos": [str(doc.Name) for doc in app.Documents]}
    except pythoncom.com_error as exc:
        return {"conectado": False, "hresult": exc.hresult, "motivo": str(exc)}
    finally:
        pythoncom.CoUninitialize()


@mcp.tool(structured_output=True)
def status_autocad() -> dict[str, object]:
    """Identifica o motor nativo e consulta desenhos abertos na sessão COM existente."""
    exe = core_console()
    return {"core_console": str(exe) if exe else None, "ezdxf": ezdxf.__version__,
            "desktop": desktop_status()}


def com_call(function):
    import pythoncom
    for attempt in range(31):
        try:
            return function()
        except pythoncom.com_error as exc:
            if exc.hresult not in {-2147418111, -2147417846} or attempt == 30:
                raise
            pythoncom.PumpWaitingMessages()
            time.sleep(0.4)


@mcp.tool(structured_output=True)
def abrir_no_autocad(arquivo: str, somente_leitura: bool = True) -> dict[str, object]:
    """Abre DWG/DXF no AutoCAD Desktop visível, reutilizando a sessão e o desenho se abertos."""
    source = drawing_path(arquivo, [".dwg", ".dxf"]).resolve()
    if os.name != "nt":
        raise RuntimeError("AutoCAD Desktop via COM requer Windows.")
    import pythoncom
    from win32com.client import GetActiveObject
    pythoncom.CoInitialize()
    try:
        with desktop_lock:
            return show_document(source, somente_leitura, GetActiveObject)
    finally:
        pythoncom.CoUninitialize()


def show_document(source, readonly, get_active):
    import pythoncom
    from win32com.client import Dispatch
    try:
        app = get_active("AutoCAD.Application")
    except pythoncom.com_error as exc:
        if exc.hresult != -2147221021:
            raise
        core = core_console()
        exe = core.with_name("acad.exe") if core else None
        if exe and exe.is_file():
            import win32api
            import win32profile
            import win32security
            token = win32security.OpenProcessToken(win32api.GetCurrentProcess(),
                                                   win32security.TOKEN_QUERY | win32security.TOKEN_DUPLICATE)
            try:
                env = win32profile.CreateEnvironmentBlock(token, False)
            finally:
                token.Close()
            subprocess.Popen([str(exe)], cwd=exe.parent, env=env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + 90
            while True:
                try:
                    app = get_active("AutoCAD.Application")
                    if app.Visible and app.GetAcadState().IsQuiescent:
                        break
                except (pythoncom.com_error, AttributeError):
                    pass  # A interface COM fica registrada antes de concluir a inicialização.
                if time.monotonic() >= deadline:
                    raise ToolError("AutoCAD não ficou disponível em 90 s. Confira a janela do aplicativo.")
                time.sleep(0.5)
        else:
            app = Dispatch("AutoCAD.Application")
    if not com_call(lambda: app.Visible):
        com_call(lambda: setattr(app, "Visible", True))
    docs = com_call(lambda: app.Documents)

    def find_document():
        for document in app.Documents:
            path = getattr(document, "FullName", "")
            if path and Path(path).resolve() == source:
                return document
        return None

    doc = com_call(find_document)
    if doc is None:
        com_call(lambda: docs.Open(str(source), readonly))
        deadline = time.monotonic() + 30
        while doc is None:
            doc = com_call(find_document)
            if doc is not None:
                break
            if time.monotonic() >= deadline:
                raise ToolError("AutoCAD abriu o arquivo, mas não confirmou seu caminho na coleção de documentos.")
            time.sleep(0.3)
    com_call(lambda: doc.Activate())
    return com_call(lambda: {"arquivo": str(doc.FullName), "ativo": str(app.ActiveDocument.Name),
                             "versao": str(app.Version), "somente_leitura": bool(doc.ReadOnly),
                             "entidades_model": int(doc.ModelSpace.Count)})


if __name__ == "__main__":
    mcp.run()
