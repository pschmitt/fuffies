# Container image for plain Docker or Podman and for the Home Assistant app.
{
  lib,
  dockerTools,
  python3,
  runCommand,
  cacert,
  fuffies,
}:
let
  # The image has no shell, so this is also the command for health checks.
  entrypoint = runCommand "fuffies-container" { } ''
    mkdir -p $out/bin
    {
      echo '#!${python3}/bin/python3 -I'
      cat ${../home-assistant/entrypoint.py}
    } > $out/bin/fuffies-container
    chmod +x $out/bin/fuffies-container
  '';
  command = "/bin/fuffies-container";
  line = "fuffies:x:1000:1000:Fuffies:/data:/bin/false";
in
dockerTools.buildLayeredImage {
  name = "ghcr.io/pschmitt/fuffies";
  tag = "latest";

  contents = [
    entrypoint
    (dockerTools.fakeNss.override {
      extraPasswdLines = [ line ];
      extraGroupLines = [ "fuffies:x:1000:" ];
    })
  ];

  # A new named volume takes over the owner of /data in the image.
  fakeRootCommands = ''
    mkdir -p ./data ./run/fuffies ./tmp
    chown 1000:1000 ./data ./run/fuffies
    chmod 0700 ./data ./run/fuffies
    chmod 1777 ./tmp
  '';

  config = {
    # Starts as root to read Home Assistant's options, then drops to uid 1000.
    Entrypoint = [
      command
      "serve"
    ];
    ExposedPorts."5050/tcp" = { };
    Volumes."/data" = { };
    WorkingDir = "/data";
    Env = [
      "FUFFIES_BIN=${lib.getExe fuffies}"
      "FUFFIES_LEDGER=/data/ledger/main.beancount"
      "FUFFIES_DATABASE=/data/fuffies.sqlite"
      "FUFFIES_INBOX=/data/inbox"
      "SSL_CERT_FILE=${cacert}/etc/ssl/certs/ca-bundle.crt"
      "PYTHONDONTWRITEBYTECODE=1"
    ];
    # Docker's own field: it does not survive a conversion to the OCI format.
    Healthcheck = {
      Test = [
        "CMD"
        command
        "health"
      ];
      Interval = 30000000000;
      Timeout = 5000000000;
      StartPeriod = 60000000000;
      Retries = 3;
    };
    Labels = {
      "org.opencontainers.image.source" = "https://github.com/pschmitt/fuffies";
      "org.opencontainers.image.version" = fuffies.version;
      "org.opencontainers.image.licenses" = "GPL-3.0-or-later";
      "org.opencontainers.image.description" = "Personal finance app on top of a Beancount ledger";
    };
  };
}
