{
  lib,
  python3,
  cacert,
  runCommand,
  makeWrapper,
  nodejs-slim,
}:
let
  requirements =
    p: with p; [
      beancount
      cryptography
      fints
      fonttools
      httpx
      pillow
      pyjwt
      pypdf
      pypdfium2
      segno
      starlette
      uvicorn
      watchfiles
    ];
  source = lib.fileset.toSource {
    root = ../.;
    fileset = lib.fileset.unions [
      ../fuffies
      ../home-assistant/entrypoint.py
      ../tests
      ../web
      ../pyproject.toml
    ];
  };
  # Its own interpreter, because the server starts the ledger reader with it.
  python = python3.withPackages requirements;
  testPython = python3.withPackages (
    p:
    requirements p
    ++ [
      p.pytest
      p.reportlab
    ]
  );
in
runCommand "fuffies-0.1.0"
  {
    pname = "fuffies";
    version = "0.1.0";
    nativeBuildInputs = [
      makeWrapper
      nodejs-slim # the tests run web/loan.js
    ];
    passthru = {
      inherit requirements source testPython;
      # What a limited token of browser-daemon has to allow (docs/sources.md).
      browserScript = builtins.hashFile "sha256" ../fuffies/sources/browser.js;
    };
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
    HOME=$TMPDIR SSL_CERT_FILE=${cacert}/etc/ssl/certs/ca-bundle.crt \
      ${testPython}/bin/python -m pytest -q -p no:cacheprovider

    mkdir -p $out/share/fuffies $out/bin
    cp -r fuffies web $out/share/fuffies/
    find $out -name __pycache__ -prune -exec rm -r {} +
    ${python}/bin/python -m compileall -q $out/share/fuffies/fuffies
    makeWrapper ${python}/bin/python $out/bin/fuffies \
      --prefix PYTHONPATH : $out/share/fuffies \
      --add-flags "-m uvicorn --factory fuffies.app:create_app --no-server-header --no-access-log"
  ''
