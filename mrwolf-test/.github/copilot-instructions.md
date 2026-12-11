> Queste istruzioni prevalgono su AGENTS.md e CLAUDE.md in caso di differenze.

# Progetto MrWolf – istruzioni per GitHub Copilot

## Contesto
Piattaforma multi-agente per consulenti funzionali Dynamics 365 F&O.
Codice in src/agent-framework-agent-basic-responses. Hosted agent su Microsoft Foundry
(agente MrWolfv2x, progetto mr-wolf-platfom, regione swedencentral), pubblicato con azd deploy.

## Ambiente
- Python 3.13 x64 gestito con uv. Usa SEMPRE .\.venv\Scripts\python.exe.
- Aggiungi dipendenze solo con `uv add`, mai con pip. Mai aggiornare agent-framework-core (fissato a 1.26.0).
- Sistema operativo Windows, terminale PowerShell.

## Vincoli da rispettare
- NON modificare i file in prompts/ esistenti (common.md, mrwolfv2.md, analyst.md,
  document_writer.md, tech_writer.md, test_engineer.md): sono l'AS IS v6.25.
  Le nuove istruzioni vanno in file NUOVI in prompts/.
- NON modificare la topologia di handoff a stella in workflow_builder.py
  (MrWolfv2 -> specialisti -> MrWolfv2) né hitl_adapter.py, salvo richiesta esplicita.
- NON modificare mrwolf_analyst_tools senza richiesta esplicita.
- MAI scrivere segreti nel codice, nei prompt, in azure.yaml o nei log. Segreti solo in .env (locale).
- MAI stampare il contenuto di .env.
- Nessuna chiamata a sistemi reali (SharePoint, Power Automate, Cosmos DB, Azure AI Search) nei test automatici:
  usa mock o l'implementazione in memoria.

## Modello Caso (versionamento a tre livelli)
1. Stato corrente: un documento per caso, sovrascritto a ogni modifica. È l'unica cosa che leggono gli agenti.
2. Storico eventi: append-only, una riga per modifica (chi, quando, oggetto, azione, campi prima/dopo, motivo).
3. Snapshot documenti: solo alle milestone (invio cliente, approvazione, consegna sviluppo).
Gli agenti leggono solo la propria "vista" dello stato corrente, mai lo storico, salvo richiesta esplicita.
Le regole di transizione di stato stanno nel codice del servizio Caso, non nei prompt.

## Stile
- Codice tipizzato, modelli pydantic, test con pytest.
- Messaggi all'utente e commenti in italiano.
- Prima di modifiche estese, proponi un piano e attendi conferma.

## Git e segreti
- Il repository ha root in C:\MrWolfv2. .env è in .gitignore: non rimuoverlo mai da lì.
- Mai usare git add -A senza aver prima verificato con git status che .env non compaia.
- Nei file .env.example, README e test usare solo valori segnaposto (es. <CHIAVE>), mai valori reali.

- Con uv usa sempre --prerelease=allow (le librerie di hosting Foundry sono in preview) e dopo ogni uv add/lock
  verifica che uv.lock contenga prerelease-mode = "allow" e che agent-framework-core resti 1.26.0.
