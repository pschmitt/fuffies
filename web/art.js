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
  search: icon('<circle cx="11" cy="11" r="6.5"/><path d="M16 16l5 5"/>'),
  close: icon('<path d="M6 6l12 12M18 6L6 18"/>'),
  back: icon('<path d="M14.5 5l-7 7 7 7"/>'),
  next: icon('<path d="M9.5 5l7 7-7 7"/>'),
};
