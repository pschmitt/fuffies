{
  lib,
  python3,
  runCommand,
  makeWrapper,
}:
let
  requirements =
    p: with p; [
      beancount
      cryptography
      httpx
      pyjwt
      segno
      starlette
      uvicorn
    ];
  source = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../fuffies
      ../tests
      ../web
      ../pyproject.toml
    ];
  };
  # Its own interpreter, because the server starts the ledger reader with it.
  python = python3.withPackages requirements;
  testPython = python3.withPackages (p: requirements p ++ [ p.pytest ]);
in
runCommand "fuffies-0.1.0"
  {
    pname = "fuffies";
    version = "0.1.0";
    nativeBuildInputs = [ makeWrapper ];
    passthru = { inherit requirements; };
    meta = {
      description = "Personal finance app on top of a Beancount ledger";
      homepage = "https://github.com/pschmitt/fuffies";
      license = with lib.licenses; [
        gpl3Plus
        gpl2Plus # fuffies/reader.py
      ];
      mainProgram = "fuffies";
    };
  }
  ''
    cp -r ${source} work && chmod -R u+w work && cd work
    HOME=$TMPDIR ${testPython}/bin/python -m pytest -q -p no:cacheprovider

    mkdir -p $out/share/fuffies $out/bin
    cp -r fuffies web $out/share/fuffies/
    find $out -name __pycache__ -prune -exec rm -r {} +
    ${python}/bin/python -m compileall -q $out/share/fuffies/fuffies
    makeWrapper ${python}/bin/python $out/bin/fuffies \
      --prefix PYTHONPATH : $out/share/fuffies \
      --add-flags "-m uvicorn --factory fuffies.app:create_app --no-server-header --no-access-log"
  ''
