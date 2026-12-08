# Eventi mantovadev

In questa cartella troverai una cartella dedicata per ogni evento.

## Convenzione struttura

Usiamo il formato:

`YYYY-MM-DD/README.md`

Esempio:

`2026-04-09/README.md`

Nella cartella dell'evento puoi aggiungere anche materiali collegati, ad esempio codice demo, slide PDF, immagini o altri asset.

## Materiali delle presentazioni

Quando un talk ha slide, codice o altri allegati, aggiungili nella cartella dell'evento e linkali in una sezione `## Risorse` alla fine del `README.md`, usando percorsi relativi.

Esempi:

- `Slide: [slides.pdf](./slides.pdf)`
- `Demo: [demo/](./demo/)`
- `Repository: [nome-progetto](https://github.com/...)`

Se per un evento non ci sono materiali da condividere, la sezione può anche essere omessa.

## Template

Per creare un nuovo evento:

1. crea la cartella `YYYY-MM-DD/`
2. copia il contenuto di [`_template.md`](./_template.md) in `README.md`
3. aggiungi eventuali asset nella stessa cartella e aggiorna `## Risorse` quando sono disponibili
4. aggiorna il sito: aggiungi l'evento in cima a [`site/js/events.js`](../site/js/events.js) copiando dal README titolo, sottotitolo e speaker così come sono (le due copie non devono divergere), con tema, data, link di iscrizione e link della diretta YouTube (è lo stesso prima e dopo l'incontro). I link vanno puliti: niente timestamp (`&t=`) né parametri di tracciamento (`si=`, `utm_...`, `fbclid`, `aff`...). Il sito lo mostra come prossimo evento fino al giorno dell'incontro e poi lo sposta da solo nell'archivio: dopo non c'è altro da fare
