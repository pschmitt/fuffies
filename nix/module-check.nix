# Evaluates the NixOS module and looks at the unit it writes.
{
  nixpkgs,
  system,
  module,
}:
let
  pkgs = nixpkgs.legacyPackages.${system};
  unitOf =
    more:
    (nixpkgs.lib.nixosSystem {
      inherit system;
      modules = [
        module
        base
        more
      ];
    }).config.systemd.units."fuffies.service".unit;
  base = {
    boot.isContainer = true;
    system.stateVersion = "26.11";
    services.fuffies = {
      enable = true;
      ledger = "/srv/finance/main.beancount";
      inbox = "/srv/finance/inbox";
      folders = [
        "/home/ada/Statements"
        "/srv/statements"
      ];
      sources = [
        {
          kind = "homeassistant";
          name = "Home Assistant";
          url = "http://ha.example.com";
          token.file = "/run/secrets/ha";
          entities = [ "sensor.checking" ];
          accounts.DE89370400440532013000 = "Assets:Bank:Checking";
        }
      ];
      vault = {
        url = "https://vault.example.com";
        ca.file = "/run/secrets/ca";
        cert.file = "/run/secrets/cert";
        key.file = "/run/secrets/key";
      };
      logos = {
        logoDevKeyFile = "/run/secrets/logo-key";
        logoDevSecretFile = "/run/secrets/logo-secret";
      };
      hostNames = [ "fuffies.example.com" ];
      oidc = {
        issuer = "https://id.example.com";
        clientSecretFile = "/run/secrets/fuffies";
      };
    };
  };
  unit = unitOf { };
  withWoob = unitOf { services.fuffies.woob.enable = true; };
in
pkgs.runCommand "fuffies-module-check" { } ''
  grep -q 'ExecStart=.*/bin/fuffies --host 127.0.0.1 --port 5050' ${unit}/fuffies.service
  grep -q 'LoadCredential=oidc:/run/secrets/fuffies' ${unit}/fuffies.service
  grep -q 'LoadCredential=source-0-token:/run/secrets/ha' ${unit}/fuffies.service
  grep -q 'FUFFIES_LOGO_DEV_KEY_FILE=%d/LOGO_DEV_KEY' ${unit}/fuffies.service
  grep -q 'LoadCredential=LOGO_DEV_SECRET:/run/secrets/logo-secret' ${unit}/fuffies.service
  grep -q 'ProtectHome=tmpfs' ${unit}/fuffies.service
  test "$(grep -c BindReadOnlyPaths= ${unit}/fuffies.service)" = 1
  grep -q 'BindReadOnlyPaths=-/home/ada/Statements' ${unit}/fuffies.service
  grep -q 'LoadCredential=vault-key:/run/secrets/key' ${unit}/fuffies.service
  if grep -q BRANDFETCH ${unit}/fuffies.service; then exit 1; fi
  if grep -q FUFFIES_WOOB ${unit}/fuffies.service; then exit 1; fi
  grep -q 'FUFFIES_WOOB=/nix/store/.*-fuffies-woob-' ${withWoob}/fuffies.service
  settings=$(grep -o '/nix/store/[^"]*-fuffies-sources.toml' ${unit}/fuffies.service)
  grep -qF 'file = "$CREDENTIALS_DIRECTORY/source-0-token"' "$settings"
  touch $out
''
