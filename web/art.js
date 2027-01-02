// Drawn for Fuffies, after the landscape and the stork of the redesigned fifty.
const STORK = `
<path class="s-dark" d="M846 146L886 34L897 40L886 96L922 12L936 18L912 92L958 34L968 42L932 112L986 68L992 80L946 138L998 112L998 126L950 166L990 158L986 172L944 196L962 196L936 240L944 250L914 300L918 314L884 366L886 382L846 424L846 440L804 462L764 488L740 420Z"/>
<path class="s-dark" d="M470 556L418 606L336 656L356 660L344 684L372 676L358 712L386 694L374 748L408 712L404 778L438 722L446 776L470 722L514 742L520 716L562 718L574 690L622 680L642 648L690 632L712 560L600 480Z"/>
<path class="s-dark" d="M690 560L782 488L830 524L812 556L826 566L800 588L812 604L772 606L760 622L700 612Z"/>
<path class="s-leg" d="M770 588L846 664L860 678M784 580L852 648L858 664"/>
<path class="s-body" d="M470 308Q488 294 506 308Q530 344 582 378Q622 384 650 376Q704 322 734 244Q776 172 852 138Q872 160 838 232Q800 330 742 432Q782 494 794 566L778 598Q706 560 674 540Q610 520 560 556Q490 580 414 610Q470 540 552 484L590 446Q560 396 520 368Q484 338 470 324Z"/>
<path class="s-beak" d="M386 290L476 306L470 324Z"/><circle class="s-dark" cx="488" cy="307" r="5"/>`;

export const landscape = `
<svg viewBox="0 0 1160 620" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">
<path class="l-sky" d="M0 0H1160V620H0Z"/>
<path class="l-far" d="M0 76Q150 84 260 100T520 66T800 74T1160 60V620H0Z"/>
<path class="l-mid" d="M0 172Q160 176 300 160T620 178T900 150T1160 166V620H0Z"/>
<path class="l-river" d="M1160 78C1040 60 930 84 1010 110C1130 146 1080 190 900 232C740 268 700 330 850 356C1010 384 1060 420 930 446C760 476 610 520 720 620H1010C930 566 890 540 1000 512C1200 460 1190 350 1040 322C930 300 930 282 1030 252C1220 196 1180 130 1160 122Z"/>
<path class="l-near" d="M0 520Q170 468 360 520T700 620H0Z"/>
<g class="stork">${STORK}</g>
</svg>`;

const icon = (path) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
export const icons = {
  month: icon('<rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.6"/><path d="M6 9.5v5M18 9.5v5"/>'),
  bookings: icon('<path d="M4 6h16M4 12h16M4 18h10"/>'),
  wealth: icon('<path d="M3 18l6-7 4 4 8-10"/><path d="M15 5h6v6"/>'),
  plan: icon('<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4M8 15l2.5 2.5L16 13"/>'),
  pay: icon('<path d="M20.5 3.5L10 14M20.5 3.5l-6.5 17-4-6.5-6.5-4z"/>'),
  settings: icon('<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>'),
  sources: icon('<path d="M12 3v11M7.5 9.5L12 14l4.5-4.5"/><path d="M3.5 14v4a2.5 2.5 0 002.5 2.5h12a2.5 2.5 0 002.5-2.5v-4"/>'),
  filter: icon('<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>'),
  cash: icon('<rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.6"/><path d="M6 9.5v.01M18 14.5v.01"/>'),
  link: icon('<path d="M10 14a4 4 0 005.7 0l3.1-3.1a4 4 0 00-5.7-5.7L12 6.3M14 10a4 4 0 00-5.7 0l-3.1 3.1a4 4 0 005.7 5.7l1.1-1.1"/>'),
  comment: icon('<path d="M5.5 4.5h13A2.5 2.5 0 0121 7v7.5a2.5 2.5 0 01-2.5 2.5H12l-4.5 4v-4h-2A2.5 2.5 0 013 14.5V7a2.5 2.5 0 012.5-2.5z"/>'),
  search: icon('<circle cx="11" cy="11" r="6.5"/><path d="M16 16l5 5"/>'),
  close: icon('<path d="M6 6l12 12M18 6L6 18"/>'),
  back: icon('<path d="M14.5 5l-7 7 7 7"/>'),
  next: icon('<path d="M9.5 5l7 7-7 7"/>'),
  upload: icon('<path d="M12 15V4M7.5 8.5L12 4l4.5 4.5"/><path d="M3.5 14v4a2.5 2.5 0 002.5 2.5h12a2.5 2.5 0 002.5-2.5v-4"/>'),
  folder: icon('<path d="M3 7a2 2 0 012-2h4l2 2.5h8a2 2 0 012 2V17a2 2 0 01-2 2H5a2 2 0 01-2-2z"/>'),
  mail: icon('<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="M3.5 7.5l8.5 6 8.5-6"/>'),
  archive: icon('<rect x="3" y="4.5" width="18" height="4.5" rx="1"/><path d="M5 9v9a1.5 1.5 0 001.5 1.5h11A1.5 1.5 0 0019 18V9M10 13h4"/>'),
  file: icon('<path d="M14 3H6.5A1.5 1.5 0 005 4.5v15A1.5 1.5 0 006.5 21h11a1.5 1.5 0 001.5-1.5V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>'),
  bank: icon('<path d="M3.5 9.5L12 4l8.5 5.5zM5.5 10v7M10 10v7M14 10v7M18.5 10v7M3.5 20h17"/>'),
  globe: icon('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c4.7 5 4.7 13 0 18-4.7-5-4.7-13 0-18z"/>'),
  house: icon('<path d="M4 11l8-7 8 7v8.5a1 1 0 01-1 1H5a1 1 0 01-1-1z"/><path d="M9.5 20.5v-6h5v6"/>'),
  wallet: icon('<path d="M18 8V5.5A1.5 1.5 0 0016.5 4h-11A2.5 2.5 0 003 6.5v11A2.5 2.5 0 005.5 20H19a2 2 0 002-2v-8a2 2 0 00-2-2H5.5"/><path d="M16.5 14h.01"/>'),
  check: icon('<circle cx="12" cy="12" r="9"/><path d="M8 12.3l2.8 2.7L16 9.5"/>'),
  alert: icon('<path d="M12 4L2.8 19.5h18.4zM12 10v4M12 16.8v.1"/>'),
  ask: icon('<circle cx="12" cy="12" r="9"/><path d="M9.6 9.6a2.5 2.5 0 113.7 2.2c-.9.5-1.3 1-1.3 1.9M12 16.7v.1"/>'),
  refresh: icon('<path d="M4 4.5V9h4.5M20 19.5V15h-4.5"/><path d="M4.5 9A8 8 0 0119.4 9M19.5 15A8 8 0 014.6 15"/>'),
  edit: icon('<path d="M4 20l1-4.5L15.7 4.8a2 2 0 012.8 0l.7.7a2 2 0 010 2.8L8.5 19zM13.5 7l3.5 3.5"/>'),
  bin: icon('<path d="M4 7h16M9 7V4.5h6V7M6.5 7l.9 13h9.2l.9-13"/>'),
  plus: icon('<path d="M12 5v14M5 12h14"/>'),
  clock: icon('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>'),
  off: icon('<circle cx="12" cy="12" r="9"/><path d="M5.7 5.7l12.6 12.6"/>'),
  people: icon('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0113 0M16 4.7a3.5 3.5 0 010 6.6M18.2 14.3a6.4 6.4 0 013.3 5.7"/>'),
  key: icon('<circle cx="8" cy="15.5" r="4"/><path d="M11 12.5l9-9M16.5 7l3 3M13.5 10l2 2"/>'),
  out: icon('<path d="M14 4H6a2 2 0 00-2 2v12a2 2 0 002 2h8M10 12h11M17 8l4 4-4 4"/>'),
  shield: icon('<path d="M12 3l7.5 3v5.5c0 4.5-3 7.8-7.5 9.5-4.5-1.7-7.5-5-7.5-9.5V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>'),
  flag: icon('<path d="M5 21V4h13l-2.5 4.2L18 12.5H5"/>'),
  basket: icon('<path d="M3.5 10h17l-1.6 8.7a1.6 1.6 0 01-1.6 1.3H6.7a1.6 1.6 0 01-1.6-1.3zM8 10l3-6M16 10l-3-6"/>'),
  fork: icon('<path d="M6.5 3v5.5a3 3 0 006 0V3M9.5 3v18M17.5 21v-7.5c-3 0-2.5-8.5 0-10.5z"/>'),
  cross: icon('<path d="M9.5 3.5h5v6h6v5h-6v6h-5v-6h-6v-5h6z"/>'),
  sun: icon('<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>'),
  moon: icon('<path d="M20 14.2A8.2 8.2 0 019.8 4a8.2 8.2 0 1010.2 10.2z"/>'),
  screen: icon('<rect x="3" y="4.5" width="18" height="12" rx="2"/><path d="M8.5 20.5h7M12 16.5v4"/>'),
  phone: icon('<rect x="6.5" y="2.5" width="11" height="19" rx="2.5"/><path d="M11 18.3h2"/>'),
  cloud: icon('<path d="M7 18.5a4.5 4.5 0 01-.6-9 6 6 0 0111.5 1.6 3.75 3.75 0 01-.4 7.4z"/>'),
  umbrella: icon('<path d="M12 4V2.5M3 12.5a9 9 0 0118 0zM12 12.5v6a2.3 2.3 0 004.6 0"/>'),
  bolt: icon('<path d="M13 2.5L5 13.5h6l-1 8 8-11h-6z"/>'),
  case: icon('<rect x="3.5" y="8" width="17" height="12" rx="2"/><path d="M9 8V5.5A1.5 1.5 0 0110.5 4h3A1.5 1.5 0 0115 5.5V8M8 8v12M16 8v12"/>'),
  car: icon('<path d="M4 17v-4.5l2-5A2 2 0 017.9 6h8.2A2 2 0 0118 7.5l2 5V17zM4.3 12.5h15.4M6.5 17v2.5M17.5 17v2.5"/>'),
  smoke: icon('<path d="M3 15h13v4H3zM19 15v4M21.5 15v4M19 12c0-3-3-2.3-3-5.5M21.5 12c0-4-2.7-4-2.7-7.5"/>'),
  film: icon('<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M10 9l5 3-5 3z"/>'),
  gym: icon('<path d="M6.5 7v10M17.5 7v10M3.5 9.5v5M20.5 9.5v5M6.5 12h11"/>'),
  book: icon('<path d="M19 17V3H6.5A1.5 1.5 0 005 4.5v15A1.5 1.5 0 006.5 21H19v-4H6.5A1.5 1.5 0 005 18.5"/>'),
  gift: icon('<rect x="3.5" y="8" width="17" height="4.5" rx="1"/><path d="M5 12.5V20h14v-7.5M12 8v12M12 8C8 8 7 6.6 7 5.3 7 3 11 3 12 8c1-5 5-5 5-2.7C17 6.6 16 8 12 8z"/>'),
  heart: icon('<path d="M12 20C5 15.5 3 12 3 8.8A4.6 4.6 0 0112 7a4.6 4.6 0 019 1.8C21 12 19 15.5 12 20z"/>'),
  percent: icon('<path d="M19 5L5 19"/><circle cx="7.5" cy="7.5" r="2.7"/><circle cx="16.5" cy="16.5" r="2.7"/>'),
  receipt: icon('<path d="M5.5 3v18l2.2-1.5L9.8 21l2.2-1.5 2.2 1.5 2.1-1.5 2.2 1.5V3zM9 8h6M9 12h6"/>'),
  bag: icon('<path d="M5.5 8h13l1 12.5h-15zM8.5 11V7a3.5 3.5 0 017 0v4"/>'),
  star: icon('<path d="M12 3.5l2.6 5.5 6 .8-4.4 4.2 1.1 6-5.3-2.9-5.3 2.9 1.1-6-4.4-4.2 6-.8z"/>'),
  tag: icon('<path d="M3.5 12V5A1.5 1.5 0 015 3.5h7l8.1 8.1a1.5 1.5 0 010 2.1l-6.4 6.4a1.5 1.5 0 01-2.1 0zM8 8h.01"/>'),
};

// Everybody names categories as they like: the first word that fits decides.
const EMBLEMS = [
  [/cash|bargeld|withdraw|retrait/i, 'cash'],
  [/grocer|supermark|lebensmittel|courses/i, 'basket'],
  [/restaurant|dining|eating|takeaway|caf[eé]|coffee|food/i, 'fork'],
  [/health|drug|pharma|medic|doctor|gesund|sant[eé]/i, 'cross'],
  [/electronic|computer|hardware|appliance|furnitur/i, 'screen'],
  [/mortgage|hous|rent|home|miete|wohn|logement/i, 'house'],
  [/phone|internet|mobile|telecom/i, 'phone'],
  [/software|online|subscri|cloud|digital/i, 'cloud'],
  [/insur|versicher|assur/i, 'umbrella'],
  [/utilit|electric|energy|heating|water|strom/i, 'bolt'],
  [/travel|holiday|vacation|hotel|reise|voyage/i, 'case'],
  [/transport|fuel|taxi|parking|vehicle|\bcars?\b|\bauto\b/i, 'car'],
  [/tobacco|smok|cigar/i, 'smoke'],
  [/entertain|leisure|movie|music|game|hobb|culture|stream/i, 'film'],
  [/sport|gym|fitness/i, 'gym'],
  [/educat|school|book|learning/i, 'book'],
  [/gift|flower|present/i, 'gift'],
  [/donat|charit|spende/i, 'heart'],
  [/tax|public|government/i, 'bank'],
  [/reimburs|refund|erstattung|rembours/i, 'refresh'],
  [/interest|zinsen/i, 'percent'],
  [/fee|charge/i, 'receipt'],
  [/shop|cloth|fashion/i, 'bag'],
  [/salary|wage|payroll|gehalt|lohn/i, 'month'],
  [/bonus|saveback|cashback|reward/i, 'star'],
  [/dividend|gain|staking|invest/i, 'wealth'],
  [/partner|shared|family|child|contribution/i, 'people'],
];
export const emblem = (category) => icons[EMBLEMS.find(([words]) => words.test(category))?.[1] || 'tag'];
