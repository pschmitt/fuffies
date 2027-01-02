"""Websites of well-known companies, so that their logo needs no search.

A name counts if it begins with one of these words. Words that are also first names
or ordinary words stand in PLAIN: they count only if nothing else is in the name.
"""

BRANDS = {}
for line in """
amazon.com amazon amzn amz audible=audible.com
apple.com apple itunes
google.com google alphabet youtube=youtube.com youtubepremium=youtube.com youtubemusic=youtube.com
microsoft.com microsoft msft xbox=xbox.com linkedin=linkedin.com github=github.com
netflix.com netflix
spotify.com spotify
disneyplus.com disneyplus disney
steampowered.com steam steamgames steampowered valve
playstation.com playstation sony
nintendo.com nintendo
openai.com openai chatgpt
anthropic.com anthropic claudeai
adobe.com adobe
dropbox.com dropbox
paypal.com paypal
klarna.com klarna
vivid.money vivid vividmoney
getmonero.org xmr monero
bitcoin.org bitcoin btc
ethereum.org ethereum
circle.com eurocoin usdcoin
dogecoin.com dogecoin
rheinmetall.com rheinmetall
deutschepost.de deutschepost
wuestenrot.de wuestenrot wustenrot
post.lu postccp
banquepopulaire.fr bpalc
ebay.com ebay kleinanzeigen=kleinanzeigen.de
etsy.com etsy
aliexpress.com aliexpress alibaba=alibaba.com temu=temu.com shein=shein.com
vinted.com vinted
rewe.de rewe
edeka.de edeka
lidl.de lidl
aldi.com aldi aldisud aldisued aldinord
kaufland.de kaufland
penny.de penny
netto-online.de netto nettomarken
norma-online.de norma
spar.de spar eurospar interspar
tegut.com tegut
globus.de globus
alnatura.de alnatura
denns-biomarkt.de denns denn
dm.de dm dmdrogerie dmdrogeriemarkt
rossmann.de rossmann
mueller.de mullerdrogerie muellerdrogerie
carrefour.fr carrefour
auchan.fr auchan
e.leclerc leclerc eleclerc
intermarche.com intermarche
monoprix.fr monoprix
franprix.fr franprix
casino.fr geantcasino
picard.fr picard
migros.ch migros
coop.ch coop
albertheijn.nl albertheijn ah
jumbo.com jumbo
tesco.com tesco
sainsburys.co.uk sainsburys
ikea.com ikea
hornbach.de hornbach
obi.de obi
bauhaus.info bauhaus
toom.de toom
leroymerlin.fr leroymerlin
castorama.fr castorama
mediamarkt.de mediamarkt mediamarktsaturn saturn=saturn.de
fnac.com fnac darty=darty.com
boulanger.com boulangercom
conrad.de conradelectronic
reichelt.de reichelt
alternate.de alternate
notebooksbilliger.de notebooksbilliger
thomann.de thomann
galaxus.de galaxus digitec=digitec.ch
otto.de otto
zalando.de zalando
aboutyou.de aboutyou
hm.com hm hennesmauritz
zara.com zara
uniqlo.com uniqlo
c-and-a.com canda
primark.com primark
decathlon.com decathlon
adidas.com adidas
nike.com nike
deichmann.com deichmann
tchibo.de tchibo
douglas.de douglas
sephora.com sephora
thalia.de thalia
hugendubel.de hugendubel
tkmaxx.de tkmaxx
action.com action
fressnapf.de fressnapf
zooplus.de zooplus
flaschenpost.de flaschenpost
lieferando.de lieferando
ubereats.com ubereats uber=uber.com
deliveroo.com deliveroo
wolt.com wolt
hellofresh.de hellofresh
mcdonalds.com mcdonalds mcdonald
burgerking.com burgerking
kfc.com kfc
subway.com subway
starbucks.com starbucks
dominos.com dominos
nordsee.com nordsee
backwerk.de backwerk
bahn.de db dbvertrieb dbfernverkehr deutschebahn dbbahn
sncf-connect.com sncf sncfconnect
ratp.fr ratp
flixbus.com flixbus flixtrain flixmobility
sbb.ch sbb
oebb.at obb oebb
bvg.de bvg
hvv.de hvv
mvv-muenchen.de mvv mvg=mvg.de
vgn.de vgn
rmv.de rmv
lufthansa.com lufthansa
eurowings.com eurowings
ryanair.com ryanair
easyjet.com easyjet
airfrance.com airfrance
klm.com klm
transavia.com transavia
booking.com booking bookingcom
airbnb.com airbnb
expedia.com expedia
hotels.com hotelscom
ibis.accor.com ibis accor=accor.com
tui.com tui
sixt.com sixt
europcar.com europcar
sharenow.com sharenow miles=miles-mobility.com
tier.app tiermobility
li.me limeride
bolt.eu bolt
blablacar.com blablacar
adac.de adac
aral.de aral
shell.com shell
esso.com esso
totalenergies.com totalenergies total
jet-tankstellen.de jet
bp.com bp
ionity.eu ionity
enbw.com enbw
tesla.com tesla
telekom.de telekom deutschetelekom
vodafone.com vodafone
o2online.de o2 telefonicagermany
1und1.de 1und1 11telecom
congstar.de congstar
aldi-talk.de alditalk
drillisch.de drillisch
orange.fr orange
free.fr free freemobile
sfr.fr sfr
bouyguestelecom.fr bouyguestelecom
sosh.fr sosh
swisscom.ch swisscom
eon.de eon
vattenfall.de vattenfall
rwe.com rwe
yello.de yello
octopus.energy octopusenergy
tibber.com tibber
edf.fr edf
engie.com engie
veolia.com veolia
rundfunkbeitrag.de rundfunkard rundfunkbeitrag ardzdf beitragsservice
allianz.com allianz
axa.com axa
huk.de huk hukcoburg huk24
ergo.com ergo
generali.com generali
cosmosdirekt.de cosmosdirekt cosmos
debeka.de debeka
devk.de devk
lvm.de lvm
r-v.de rv ruv
signal-iduna.de signaliduna
gothaer.de gothaer
zurich.com zurich
maif.fr maif
macif.fr macif
matmut.fr matmut
maaf.fr maaf
tk.de technikerkrankenkasse
aok.de aok
barmer.de barmer
dak.de dak
ing.com ing ingdiba diba ingdirect
commerzbank.de commerzbank
comdirect.de comdirect
deutsche-bank.de deutschebank
postbank.de postbank
norisbank.de norisbank
dkb.de dkb deutschekreditbank
n26.com n26
bunq.com bunq
revolut.com revolut
wise.com wise transferwise
sparkasse.de sparkasse
consorsbank.de consorsbank
hypovereinsbank.de hypovereinsbank unicredit=unicreditgroup.eu
santander.com santander
targobank.de targobank
traderepublic.com traderepublic
scalable.capital scalablecapital
flatexdegiro.com flatex degiro
coinbase.com coinbase
kraken.com kraken
bitpanda.com bitpanda
binance.com binance
boursobank.com boursobank boursorama
lcl.fr lcl
bnpparibas.com bnpparibas bnp
societegenerale.com societegenerale socgen
credit-agricole.fr creditagricole
creditmutuel.fr creditmutuel
cic.fr cic
labanquepostale.fr labanquepostale
caisse-epargne.fr caisseepargne
fortuneo.fr fortuneo
hellobank.fr hellobank
laposte.fr laposte
ubs.com ubs
americanexpress.com americanexpress amex
mastercard.com mastercard
visa.com visa
deutschepost.de deutschepost
dhl.com dhl
hermesworld.com hermes
ups.com ups
dpd.com dpd
fedex.com fedex
gls-group.com gls
mondialrelay.fr mondialrelay
hetzner.com hetzner
ovhcloud.com ovh ovhcloud
netcup.com netcup
ionos.com ionos strato=strato.de
scaleway.com scaleway
cloudflare.com cloudflare
digitalocean.com digitalocean
aws.amazon.com aws amazonwebservices
namecheap.com namecheap
gandi.net gandi
tailscale.com tailscale
proton.me proton protonag
mullvad.net mullvad
backblaze.com backblaze
1password.com 1password
bitwarden.com bitwarden
wikimedia.org wikimedia wikipedia
patreon.com patreon
fsf.org freesoftwarefoundation
urbansportsclub.com urbansportsclub urbansports
mcfit.com mcfit
fitx.de fitx
gymondo.com gymondo
strava.com strava
komoot.com komoot
garmin.com garmin
eventim.de eventim ctseventim
ticketmaster.com ticketmaster
cinemaxx.de cinemaxx
uci-kinowelt.de ucikinowelt
nytimes.com newyorktimes nytimes
spiegel.de spiegel derspiegel
zeit.de zeitverlag diezeit
faz.net faz
lemonde.fr lemonde
lego.com lego
bosch.com bosch
ifixit.com ifixit
logitech.com logitech
samsung.com samsung
dyson.com dyson
fairphone.com fairphone
framework.com frameworkcomputer
raspberrypi.com raspberrypi
century21.fr century21
archive.org internetarchive
grundvers.de grundeigentumerversicherung
kereis.com kereis cbpfrance
lecrobag.de lecrobag
immobilienscout24.de immobilienscout immoscout
goflink.com flink
blume2000.de blume2000
schaefers-brot.de schaeferdeinbaecker
steinecke.de steinecke
billa.at billa
budni.de budni
envivas.de envivas
wiener-feinbaecker.de wienerfeinbacker wienerfeinbaeckerei
kamps.de kamps
sumup.com sumup
mucsarnok.hu mucsarnok
libri.de libri
viator.com viator
tropical-islands.de tropicalisl
gocardless.com gocardless
whsmith.co.uk whsgermany
uem-metz.fr uem
cora.fr cora
takeaway.com takeawaycom
wasabi.com wasabitechnologi wasabitechnologies
lepetitvapoteur.com lepetitvapoteur
newrest.eu newrest
numericable.fr numericable ncnumericable
sanef.com sanef
sushishop.fr sushishop
nextbike.de nextbike
post.lu posttelecom
cactus.lu cactus
bpce.fr bpceprevoyanc bpceprevoyance
monoprix.fr monopstation
7-eleven.com 7eleven
oracle.com oracle
digitalriver.com digitalriver
arbeitsagentur.de bundesagenturfuerarbeit bundesagenturfurarbeit familienkasse
costacoffee.com costacoffee
selecta.com selecta
banquepopulaire.fr bplorrainechampagne banquepopulaire
lcl.fr assurancelcl
iassure.com iassure
nixos.org nixos
softwareheritage.org softwareheritage
hansainvest.com hansainvest
kgal.de kgal
supermarchesmatch.fr supermarchematch supermarchematc
burton.com burton
lebara.com lebara
bahn.de dbvertriebg
impots.gouv.fr directiongeneraledesfinance directiongeneraledesfinances dgfip
thetrainline.com trainline thetrainline
nabucasa.com nabucasa
orpi.com orpi
nexity.fr nexity
foncia.com foncia
laforet.com laforet
engelvoelkers.com engelvoelkers
vonovia.de vonovia
""".strip().splitlines():
    site, *names = line.split()
    for name in names:
        name, _, other = name.partition("=")
        BRANDS[name] = other or site

PLAIN = frozenset("""
action ah alphabet alternate bauhaus bolt booking bosch bp burton bvg cactus canda coop cora cosmos db
deichmann diba disney dm douglas dyson ergo flink free globus gls hermes hm hornbach hugendubel huk ing jet
jumbo kamps leclerc mcdonald miles mvv newrest nike nordsee norma obi orange otto penny picard proton reichelt
rossmann rv samsung saturn selecta shell sixt spar spiegel steam strato subway tesla thalia thomann toom total
tui ups valve viator visa vivid wise wolt zara zurich
""".split())

# Their logos reach the edge without a ground of their own, so the app leaves some room around them.
TIGHT = frozenset("""
home-assistant.io
1password.com adidas.com airbnb.com albertheijn.nl aldi.com apple.com backblaze.com binance.com bitcoin.org
blablacar.com booking.com bp.com budni.de burgerking.com burton.com bvg.de cloudflare.com comdirect.de
congstar.de conrad.de consorsbank.de costacoffee.com creditmutuel.fr denns-biomarkt.de digitalocean.com
digitec.ch dm.de dominos.com dpd.com drillisch.de dropbox.com esso.com ethereum.org faz.net fedex.com fitx.de
flaschenpost.de fortuneo.fr fressnapf.de github.com gls-group.com google.com gothaer.de gymondo.com
hellobank.fr hotels.com hugendubel.de huk.de hypovereinsbank.de ikea.com kereis.com klm.com komoot.com
kraken.com lcl.fr lebara.com lecrobag.de leroymerlin.fr li.me lieferando.de linkedin.com maif.fr
mastercard.com matmut.fr mcdonalds.com mcfit.com miles-mobility.com mullvad.net mvv-muenchen.de nabucasa.com
namecheap.com nexity.fr notebooksbilliger.de nytimes.com octopus.energy openai.com otto.de ovhcloud.com
patreon.com picard.fr r-v.de ratp.fr rewe.de rundfunkbeitrag.de saturn.de scaleway.com shell.com spar.de
starbucks.com steinecke.de strava.com sumup.com sushishop.fr swisscom.ch temu.com tesco.com tibber.com
tkmaxx.de transavia.com ubereats.com ubs.com ups.com urbansportsclub.com veolia.com vinted.com vivid.money
vodafone.com wiener-feinbaecker.de wikimedia.org xbox.com zalando.de zurich.com
""".split())


def brand(words):
    """The website for a name, given as its folded words, or None."""
    for count in range(min(len(words), 4), 0, -1):
        name = "".join(words[:count])
        if name in BRANDS and (count == len(words) or name not in PLAIN):
            return BRANDS[name]
    return None
