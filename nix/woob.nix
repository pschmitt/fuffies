# What FUFFIES_WOOB names: a Python with Woob, and the bank modules Fuffies has a source for.
#
# Woob would fetch its modules from the internet and update them by itself. Here they are pinned: the package in
# nixpkgs has none, and the ones of the last release are too old for the banks' web sites of today.
{
  lib,
  python3,
  fetchFromGitLab,
  runCommand,
  makeBinaryWrapper,
}:
let
  modules = fetchFromGitLab {
    owner = "woob";
    repo = "woob";
    rev = "851379c409ceeb66e3e99a6f3b26881f8d3f469a"; # 2026-12-19
    hash = "sha256-1NLiSi6TmSiHMECfwWnhE/EwhPDxqHU27JDWAv2OlTc=";
  };
  python = python3.withPackages (p: [
    p.woob
    p.pysocks # for a SOCKS proxy
  ]);
in
runCommand "fuffies-woob-${python3.pkgs.woob.version}-2026-12-19"
  {
    nativeBuildInputs = [ makeBinaryWrapper ];
    meta = {
      description = "Woob with its modules for BoursoBank and LCL";
      homepage = "https://woob.tech";
      license = lib.licenses.lgpl3Plus;
    };
  }
  ''
    mkdir -p $out/bin $out/modules
    makeWrapper ${python}/bin/python $out/bin/python
    cp -r ${modules}/modules/{boursorama,lcl} $out/modules/
    cp ${modules}/COPYING* $out/modules/
  ''
