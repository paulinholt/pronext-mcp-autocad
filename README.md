# pronext-mcp-autocad

Servidor MCP local para criar desenhos 2D em DXF, gerar DWG com o motor da Autodesk e abrir o resultado no AutoCAD Desktop. Os comandos de arquivo recebem caminhos absolutos. As alterações são entregues em um destino novo.

## Ferramentas

| Nome no cliente | Operação |
| --- | --- |
| `status_autocad` | Informa a localização do Core Console, a versão do ezdxf e os documentos da sessão COM em execução. |
| `criar_dxf` | Cria um DXF R2018 em milímetros com linhas, círculos, textos e polilinhas 2D. As camadas indicadas são criadas automaticamente. |
| `acrescentar_dxf` | Acrescenta um lote de entidades a um DXF existente. Mantém as unidades do arquivo de origem e devolve os identificadores das novas entidades. |
| `inspecionar_desenho` | Lê DWG ou DXF, informa camadas e contagens e lista entidades do espaço de modelo com filtro de camada e paginação. |
| `converter_desenho` | Converte DXF em DWG 2018 ou DWG em DXF pelo AutoCAD Core Console. |
| `abrir_no_autocad` | Exibe o desenho na interface do AutoCAD pela automação COM. Inicia o aplicativo quando necessário e devolve o documento ativo e o número de entidades. A abertura usa somente leitura por padrão. |

## Inicialização

No computador de desenvolvimento, o interpretador é `C:\Program Files\Python311\python.exe`. Cadastre o servidor com o nome acima, transporte `stdio`, o executável Python em `command` e o caminho absoluto de `server.py` como único item de `args`. O diretório de trabalho do cliente pode ser qualquer pasta.

Para instalar em outro computador, execute na pasta deste servidor:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Use o executável do ambiente virtual no cadastro. O fluxo DWG requer AutoCAD para Windows com Core Console. A detecção procura `accoreconsole.exe` nas instalações em `%ProgramFiles%\Autodesk`. A variável de ambiente `PRONEXT_ACCORECONSOLE` permite escolher outro caminho. O acesso à interface requer AutoCAD Desktop registrado em COM na sessão do usuário.

## Exemplo para a aula

Peça ao cliente, indicando uma pasta existente:

> Crie Aula.dxf em milímetros. Desenhe uma linha de (0, 0) até (100, 0) e um círculo de raio 10 centrado em (50, 25), ambos na camada PLANTA. Converta para Aula.dwg, confira a contagem por tipo e abra o DWG no AutoCAD.

O modelo de entrada da geometria aceita, por exemplo, `{"tipo":"circulo","centro":[50,25],"raio":10,"camada":"PLANTA"}`. Linhas usam `inicio` e `fim`, textos usam `posicao`, `conteudo` e `altura`, e polilinhas usam `pontos` e `fechada`. A consulta toma coordenadas e entidades do espaço de modelo. Blocos e objetos personalizados são identificados pelo tipo. A conversão usa cópia temporária do arquivo principal e não empacota referências externas.

## Pesquisa no GitHub

Consulta em 27/11/2026 por servidores MCP específicos de AutoCAD com termos como `AutoCAD MCP pywin32`, `AutoCAD MCP DXF` e `AutoCAD MCP layers`. Foram conferidos o código das revisões abaixo e a licença MIT indicada pela API do GitHub para cada repositório. O código Pronext foi implementado para este projeto.

| Repositório e implementação consultada | Recurso observado | Aplicação no Pronext |
| --- | --- | --- |
| [dcc-mcp/dcc-mcp-autocad, transporte COM](https://github.com/dcc-mcp/dcc-mcp-autocad/blob/591edd7c06eb5c83aa3c54bf66d1da3ed6567c56/src/dcc_mcp_autocad/transports/com_transport.py) e [Core Console](https://github.com/dcc-mcp/dcc-mcp-autocad/blob/591edd7c06eb5c83aa3c54bf66d1da3ed6567c56/src/dcc_mcp_autocad/transports/core_console.py) | COM para a interface e um processo independente para o motor nativo. O acesso COM trata recusas temporárias do aplicativo. | Conversão nativa e abertura visível são operações distintas. O servidor tenta novamente apenas quando o AutoCAD retorna os códigos de ocupado previstos. |
| [C48H74/autocad-mcp, motor DXF](https://github.com/C48H74/autocad-mcp/blob/b296bf0508bbbe9d244b821624a97a6b6d2ca5d9/src/autocad_mcp/dxf_engine.py) | Escrita temporária de DXF, consulta por camada e identificação por handle. | Gravação em destino novo após releitura, retorno de identificadores e consulta paginada. |
| [Porta048/AutoCad-MCP, controlador CAD](https://github.com/Porta048/AutoCad-MCP/blob/ea45dd8069be8b482a70561c5aacdc51576aa859/src/autocad_mcp/cad_controller.py) | Primitivas geométricas com parâmetros específicos, camadas e controle do aplicativo Windows. | Entrada tipada por primitiva, criação em lote e verificação do documento ativo na interface. |

## Verificação reproduzível

Na pasta deste servidor, com o mesmo interpretador do cadastro:

```powershell
python verificar.py
python verificar.py --nativo
python verificar.py --desktop
```

O teste inicia o servidor por stdio e usa o cliente do SDK MCP para negociar a sessão, listar ferramentas e chamar operações. O primeiro nível verifica criação, acréscimo, proteção contra sobrescrita e paginação. O nível nativo faz a ida e a volta entre DXF e DWG. O nível desktop também abre o DWG gerado e consulta a sessão via COM. O teste fecha o desenho temporário ao terminar.

Em AutoCAD 2024, a inspeção do DWG retornou duas linhas, um círculo, um texto acentuado e uma polilinha fechada. O AutoCAD Desktop confirmou o mesmo arquivo e cinco entidades em `ModelSpace`. O fluxo passou com uma sessão existente e, após o ajuste de espera pela inicialização do COM, em duas partidas consecutivas com o aplicativo fechado. A geometria testada usa arquivos autônomos e coordenadas XY.
