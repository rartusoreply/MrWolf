# Mappatura tecnica AS IS v6.25

Il pacchetto non sostituisce né modifica le istruzioni di Analyst. Questa tabella mostra dove sono applicati i vincoli relativi ai tre strumenti.

| Regola v6.25 | Implementazione |
|---|---|
| Solo i tre tool autorizzati in Analyst | `AnalystToolbox.agent_framework_tools()` restituisce esclusivamente i tre operationId richiesti; `AnalystToolRuntime` non modifica altri agenti. |
| Parametri completi | Modelli Pydantic `extra="forbid"`; tutti i campi obbligatori del contratto sono richiesti prima della rete. |
| Team operativo | `team` è obbligatorio e limitato a `BU1`, `BU2`, `BU3`. |
| Nome `<CLIENTE>-<CRID>.md` | Validazione canonica cliente, CRID senza spazi/caratteri vietati e blocco path traversal. |
| Ricerca funzionale in inglese, senza dati cliente | Endpoint e schema fissi; controllo preventivo su clienti canonici e identificativi evidenti. |
| Una chiamata raw, nessun retry nascosto | Ogni metodo di `AnalystOpenApiClient` esegue una sola richiesta HTTP. |
| Scrittura verificata | `VerifiedFunctionalSpecSaver`: scrittura → verifica TEMP → eventuale retry identico → seconda verifica. |
| Risposta scrittura vuota/timeout = incerta | La verifica viene eseguita prima di considerare un retry. |
| Max un retry della scrittura e max due verifiche | Limiti strutturali nel coordinatore e test automatici. |
| Successo solo con `esiste: true` | `VerifiedSaveOutcome.success` diventa `True` esclusivamente dopo verifica positiva. |
| Errori di validazione/configurazione | Nessun dato inventato e nessun nuovo tentativo automatico non correggibile. |
| Segreti | Chiavi e URL firmati sono `SecretStr`; nessuna firma nei sorgenti/OpenAPI; query URL rimossa dai dettagli. |
| Nessun contenuto grezzo dello strumento all'utente | I wrapper Agent Framework restituiscono testo tecnico sintetico, non il JSON HTTP grezzo. |
