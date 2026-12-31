"""How to get from a bank's start page to its export, for browser.py.

A recipe is plain data for browser.js. Every value that names something on a page
is a list of Playwright selectors, and the first visible one counts.

    start     the page to open; without a session the bank shows its sign-in there
    origins   the only addresses where the user name, password or a code are typed
    ready     signs that the user is signed in
    user, password, code      the input fields; `boxes` names those with one box per digit
    next      the button that sends a form, else Enter does
    send      the button that sends the boxes, where the last digit does not
    stay      the box that keeps this browser signed in or known
    approve   signs that the bank waits for its app
    refused   signs that the user name, password or code is wrong
    bot       signs of a bot check. It is never worked around: a person takes over.
    dismiss   what refuses optional cookies
    steps     the way to the file, one after the other. A step is one of click,
              fill (since | until), mark (remember the list of exports) and take (the
              download); `maybe` steps can be missing.

UNCHECKED: nobody has run these against the real sites yet. They follow public
descriptions, named at each recipe. When a site differs, the source says at which
step, and nothing else happens.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Recipe:
    title: str
    longest: int  # days one export may cover
    page: dict = field(repr=False)


def button(words):
    return [f"role=button[name=/{words}/i]", f"role=link[name=/{words}/i]"]


def labelled(words):
    return [f"role=combobox[name=/{words}/i]", f"role=button[name=/{words}/i]"]


def option(words):
    return [f"role={role}[name=/{words}/i]" for role in ("option", "menuitem", "menuitemradio", "radio")]


DAYS = {"en-US": "mm/dd/yyyy", "de": "dd.mm.yyyy", "": "dd/mm/yyyy"}  # by the language of the page
BOT = ['iframe[src*="captcha" i]', 'iframe[title*="captcha" i]', 'iframe[src*="challenges.cloudflare.com"]',
       "#captcha-standalone"]

RECIPES = {
    # The way to the file and its settings:
    # https://www.paypal.com/us/cshelp/article/how-do-i-view-and-download-statements-and-reports-help145 and
    # https://www.putler.com/blog/export-paypal-transactions/ (Activity > All reports > Activity report, or
    # /reports/dlog; transaction type, date range, format, Create report, Refresh, Download).
    # UNCHECKED: every selector, and whether private accounts get the same page as business ones.
    "paypal": Recipe("PayPal", 364, {
        "start": "https://www.paypal.com/reports/dlog",
        "origins": ["https://www.paypal.com"],
        "ready": button("create report|bericht erstellen|créer un rapport"),
        "user": ['input[name="login_email"]'],
        "password": ['input[name="login_password"]'],
        "next": ["#btnNext", "#btnLogin", *button("^(next|weiter|suivant|log in|einloggen|connexion)$")],
        "code": ['input[autocomplete="one-time-code"]', 'input[name="otpCode"]', 'input[id^="ci-otpCode"]'],
        "boxes": ["code"],
        "send": ["#securityCodeSubmit"],  # seen on the real page
        "stay": ["role=checkbox[name=/trust this device|gerät vertrauen|remember this device"
                 "|confiance|mémoriser cet appareil/i]"],
        "approve": ["text=/open the paypal app|öffnen sie die paypal-app|ouvrez l.application paypal/i"],
        "refused": ["text=/some of your info isn.t correct|check your (email|entries)|angaben sind (nicht|leider)"
                    "|überprüfen sie ihre (eingaben|e-mail)"
                    "|informations (saisies )?(ne sont pas correctes|sont incorrectes)"
                    "|code (saisi )?(est |n.est pas )(incorrect|invalide|correct|valide)/i"],
        "bot": BOT,
        "dismiss": ["#bannerDeclineButton"],
        "steps": [
            {"name": "transaction type", "click": labelled("transaction type|transaktionsart|type de transaction")},
            {"name": "balance affecting", "click": option("balance affecting|guthabenrelevant"
                                                          "|auswirkung auf (das )?guthaben|affectant le solde")},
            {"name": "date range", "click": labelled("date range|zeitraum|période")},
            {"name": "custom dates", "maybe": True, "click": option("custom|benutzerdefiniert|personnalis")},
            {"name": "first day", "fill": "since", "form": DAYS,
             "at": ["role=textbox[name=/start|from|von|beginn|début/i]"]},
            {"name": "last day", "fill": "until", "form": DAYS,
             "at": ["role=textbox[name=/end|^to|bis|ende|fin/i]"]},
            {"name": "format", "click": labelled("format")},
            {"name": "CSV", "click": option("^csv")},
            {"name": "list of reports", "mark": "table tbody tr"},
            {"name": "create report", "click": button("create report|bericht erstellen|créer un rapport")},
            {"name": "download", "rows": "table tbody tr", "seconds": 300,
             "take": button("download|herunterladen|télécharger"),
             "again": button("^(refresh|aktualisieren|actualiser)$")},
        ]}),
    # The sign-in fields are the ones several public programs for the web app use, e.g.
    # https://github.com/dmarts05/golden-butterfly-updater. The way to the export is described for the app:
    # https://aktiengram.de/trade-republic-csv-export-neuer-kundenservice/ (Kontoauszüge > Transaktionsexport).
    # UNCHECKED: whether the web app has that export at all, its address and every selector behind the sign-in.
    "traderepublic": Recipe("Trade Republic", 3650, {
        "start": "https://app.traderepublic.com/profile/transactions",
        "origins": ["https://app.traderepublic.com"],
        "ready": [".timeline__entry", 'a[href^="/profile"]'],
        "user": ["#loginPhoneNumber__input"],
        "password": ["#loginPin__input input"],
        "code": ["#smsCode__input input"],
        "boxes": ["password", "code"],
        "next": ['form button[type="submit"]'],
        "approve": ["text=/confirm (the login )?in (the|your) app|in der app bestätigen/i"],
        "refused": ["text=/wrong (pin|code)|(pin|code) (is|ist) (incorrect|wrong|falsch|ungültig)|falsche pin/i"],
        "bot": BOT,
        # The form offers the necessary cookies alone, by a box and its button.
        "dismiss": [],
        "steps": [
            {"name": "profile", "maybe": True, "click": ['a[href="/profile"]', *button("^profile?$")]},
            {"name": "account statements", "click": button("kontoauszüge|account statements|relevés de compte")},
            {"name": "transaction export", "click": button("transaktionsexport|transaction export"
                                                           "|export des transactions")},
            {"name": "whole period", "maybe": True, "click": [*option("^(all|alle|gesamt|tout)"),
                                                              *button("^(all|alle|gesamt|tout)")]},
            {"name": "create", "maybe": True, "click": button("^(create|erstellen|créer)")},
            {"name": "download", "take": button("download|herunterladen|télécharger|teilen|share")},
        ]}),
}
