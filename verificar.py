"""Teste pelo cliente MCP stdio. Use --nativo e --desktop no Windows com AutoCAD."""
import argparse
import asyncio
import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def run(nativo, desktop):
    command = StdioServerParameters(command=sys.executable, args=[str(Path(__file__).with_name("server.py").resolve())])
    with TemporaryDirectory(prefix="pronext-cad-") as tmp:
        root = Path(tmp)
        original = str(root / "Aula elétrica.dxf")
        changed = str(root / "Revisão 2.dxf")
        dwg = str(root / "Revisão 2.dwg")
        async with stdio_client(command) as (reader, writer), ClientSession(reader, writer) as client:
            handshake = await client.initialize()
            assert handshake.server_info.name == "pronext-mcp-autocad"
            tools = await client.list_tools()
            print(handshake.server_info.name, len(tools.tools), "ferramentas")

            async def call(name, **args):
                result = await client.call_tool(name, args, read_timeout_seconds=180)
                assert not result.is_error, result.content
                return result.structured_content

            print(await call("status_autocad"))
            items = [
                {"tipo": "linha", "inicio": [0, 0], "fim": [50, 0], "camada": "PLANTA"},
                {"tipo": "circulo", "centro": [50, 25], "raio": 5, "camada": "PLANTA"},
                {"tipo": "texto", "conteudo": "Aula elétrica", "altura": 3, "posicao": [1, 2]},
                {"tipo": "polilinha", "pontos": [[0, 0], [0, 9], [9, 9]], "fechada": True}
            ]
            assert (await call("criar_dxf", destino=original, entidades=items))["adicionadas"] == 4
            digest = hashlib.sha256(Path(original).read_bytes()).digest()
            duplicate = await client.call_tool("criar_dxf", {"destino": original, "entidades": items})
            assert duplicate.is_error
            await call("acrescentar_dxf", origem=original, destino=changed, entidades=items[:1])
            assert hashlib.sha256(Path(original).read_bytes()).digest() == digest
            page = await call("inspecionar_desenho", arquivo=changed, camada="planta", inicio=1, limite=1)
            assert page["total_filtrado"] == 3 and page["entidades"][0]["raio"] == 5
            if nativo or desktop:
                await call("converter_desenho", origem=changed, destino=dwg)
                summary = await call("inspecionar_desenho", arquivo=dwg)
                assert summary["por_tipo"] == {"LINE": 2, "CIRCLE": 1, "TEXT": 1, "LWPOLYLINE": 1}
                assert summary["entidades"][2]["conteudo"] == "Aula elétrica"
                await call("converter_desenho", origem=dwg, destino=str(root / "Retorno.dxf"))
                print("DWG reaberto no Core Console", summary["por_tipo"])
            if desktop:
                from win32com.client import GetActiveObject
                try:
                    opened = await call("abrir_no_autocad", arquivo=dwg)
                    print(opened)
                    assert Path(opened["arquivo"]).resolve() == Path(dwg).resolve() and opened["entidades_model"] == 5
                    assert opened["somente_leitura"] is True
                    status = await call("status_autocad")
                    assert opened["ativo"] in status["desktop"]["documentos"]
                finally:
                    app = GetActiveObject("AutoCAD.Application")
                    for doc in app.Documents:
                        if doc.FullName and Path(doc.FullName).resolve() == Path(dwg).resolve():
                            doc.Close(False)
                            break
        print("Verificação concluída.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--nativo", action="store_true")
    parser.add_argument("--desktop", action="store_true")
    options = parser.parse_args()
    asyncio.run(run(options.nativo, options.desktop))
