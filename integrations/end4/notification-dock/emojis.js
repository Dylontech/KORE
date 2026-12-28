// Which emoji goes with each notification. The first rule that matches wins.
// `app` and `title` are optional regular expressions; `urgent: true` only matches urgent ones.
// After editing this file run install-dock.sh again. Replacing an image needs nothing else.

var directory = "@KORE_EMOJIS@"  // Written by install-dock.sh.

var rules = [
    { app: /^Kore$/, title: / te mandó (un mensaje|\d+ mensajes)$/, file: "10_feliz.png" },
    { app: /^Kore$/, title: /^Alarma\b/, file: "13_asustada.png" },
    { app: /^Kore$/, title: /^Recordatorio\b/, file: "06_piensalo.png" },
    { app: /^Kore$/, title: /desconectado$|^No (pude|se pudo|envié) /, file: "11_llorando.png" },
    { app: /^Kore$/, title: /^Trabajo sin guardar/, file: "04_this_is_fine.png" },
    { app: /^Kore$/, title: /^Vencimiento cercano/, file: "05_sorpresa_pikachu.png" },
    { app: /^Kore$/, title: /vas a jugar/, file: "17_presumida.png" },
    { app: /^Kore$/, title: /una pausa/, file: "15_con_sueno.png" },
    { app: /^Kore$/, title: /^(Correo nuevo|\d+ correos nuevos)$/, file: "01_nerd.png" },
    { title: /^(sin conexión|conectividad limitada)/i, file: "12_enojada.png" },
    { app: /^Shell$/, title: /^(batería (críticamente )?baja|low battery|critically low battery)/i, file: "07_pc_en_llamas.png" },
    { title: /^(descarga completada|lista terminada)/i, file: "09_stonks.png" },
    { urgent: true, file: "13_asustada.png" },
    { file: "14_pensando.png" },
]

function fileFor(app, title, urgent) {
    const rule = rules.find(rule => (!rule.app || rule.app.test(app)) && (!rule.title || rule.title.test(title))
        && (!rule.urgent || urgent))
    return rule ? rule.file : ""
}

function sourceFor(app, title, urgent) {
    const file = fileFor(app, title, urgent)
    return file ? "file://" + (directory + "/" + file).split("/").map(encodeURIComponent).join("/") : ""
}
