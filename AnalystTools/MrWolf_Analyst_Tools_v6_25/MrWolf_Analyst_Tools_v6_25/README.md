# Mr Wolf — Analyst OpenAPI Tools v6.25

Pacchetto Python pronto per VS Code che integra **esclusivamente in `Analyst`** i tre strumenti richiesti:

1. `cerca_documentazione_standard`
2. `salva_specifica_funzionale`
3. `verificaEsistenzaFile`

Il pacchetto non modifica il grafo, gli executor, gli handoff o le istruzioni del workflow multi-agente già validato. La patch riguarda soltanto la lista `tools` usata per costruire `Analyst`.

## Garanzie implementate

- Contratti Pydantic stretti per tutti i parametri OpenAPI.
- `team` obbligatorio e limitato a `BU1`, `BU2`, `BU3`.
- Nome file obbligatorio `<CLIENTE>-<CRID>.md`, clienti canonici v6.25 e blocco path traversal.
- Ricerca MS Learn con `api-version=2024-07-01`, `top` 1–8 e `select` fisso.
- Blocco preventivo di nomi cliente e identificativi evidenti nelle query MS Learn.
- Nessun retry HTTP nascosto nelle tre operazioni raw.
- Coordinatore deterministico `VerifiedFunctionalSpecSaver` per la sequenza v6.25:
  scrittura → verifica → al massimo un retry identico → seconda verifica.
- Una risposta vuota/timeout della scrittura è trattata come **incerta**: si verifica prima di ripetere.
- Il successo è possibile solo dopo `verificaEsistenzaFile` con esito positivo.
- URL firmati e chiavi sono letti solo dall’ambiente; query string, payload e credenziali non entrano nei log o nei messaggi di errore.
- I tre file OpenAPI sotto `openapi/` sono normalizzati e privi di firme.

## Installazione in VS Code

```powershell
cd MrWolf_Analyst_Tools_v6_25
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[agent-framework,dev]"
```

Su Linux/macOS, attivare con `source .venv/bin/activate`.

## Configurazione sicura

Copiare `.env.example` in `.env` **solo per sviluppo locale**. `.env` è escluso da Git.

Per l’ambiente `azd` usare secret/variabili dell’ambiente, senza salvarle nel codice:

```powershell
azd env set MRWOLF_SEARCH_ENDPOINT "https://<search-service>.search.windows.net"
azd env set MRWOLF_SEARCH_API_KEY "<secret>"
azd env set MRWOLF_SAVE_URL "<url-trigger-firmato-completo>"
azd env set MRWOLF_VERIFY_URL "<url-trigger-firmato-completo>"
```

In produzione preferire secret store/managed configuration del runtime. Le firme `sig` sono credenziali: non devono comparire in sorgenti, commit, screenshot, ticket o log.

## Modifica minima a `workflow_builder.py`

Il file `examples/workflow_builder_patch.py` mostra il pattern completo. Nel progetto esistente sono sufficienti questi passaggi:

```python
from mrwolf_analyst_tools import AnalystToolRuntime

analyst_tool_runtime = AnalystToolRuntime.from_env()

analyst = Agent(
    client=existing_client,
    name="Analyst",
    instructions=existing_analyst_instructions_v6_25,  # invariato
    tools=analyst_tool_runtime.analyst_tools(existing_analyst_tools),
)
```

Tutto il codice successivo che costruisce il workflow rimane invariato. Non associare i tool a `MrWolfv2`, `DocumentWriter`, `TestEngineer` o `TechWriter`.

## Semantica AS IS v6.25

Le funzioni raw fanno **una sola chiamata reale**. Il prompt v6.25 continua a governare la sequenza dell’agente. Per un punto di chiamata deterministico non-LLM è disponibile:

```python
from mrwolf_analyst_tools.models import SaveFunctionalSpecRequest

outcome = await analyst_tool_runtime.verified_saver.save_verified(
    SaveFunctionalSpecRequest(
        fileName="IRPLAST-CR26-45.md",
        fileContent=documento_markdown_approvato,
        featureName="Nome per esteso della feature",
        team="BU2",
    )
)
```

Il coordinatore applica:

1. una scrittura con tutti i parametri;
2. una verifica su `TEMP`;
3. in caso di `esiste: false` o esito tecnico incerto, un solo retry della scrittura con payload business identico;
4. una seconda e ultima verifica;
5. nessun successo senza verifica positiva.

Gli errori di autenticazione/configurazione/validazione non provocano tentativi con dati inventati.

## Test e build

```powershell
pytest -q
ruff check .
python -m build
```

I test coprono contratti, privacy della ricerca, segreti, singola chiamata raw, verifica obbligatoria, risposta vuota, retry identico e fallimento dopo il budget previsto.

## Checklist di integrazione

- [ ] Ruotare le firme Power Automate eventualmente già condivise fuori dal secret store.
- [ ] Impostare le quattro variabili richieste nell’ambiente `azd`/Foundry.
- [ ] Aggiungere i tool soltanto alla costruzione di `Analyst`.
- [ ] Non cambiare prompt v6.25, nomi executor, edge o handoff.
- [ ] Eseguire `pytest -q` e `ruff check .`.
- [ ] Eseguire un test in Foundry e verificare la traccia `executor.process Analyst` / `invoke_agent Analyst`.
- [ ] Provare scrittura in `BUx/Specifiche/TEMP` e confermare che il successo segua una verifica reale.
