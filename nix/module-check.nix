# Evaluates the NixOS module and looks at the unit it writes.
{
  nixpkgs,
  system,
  module,
}:
let
  pkgs = nixpkgs.legacyPackages.${system};
  nixos = nixpkgs.lib.nixosSystem {
    inherit system;
    modules = [
      module
      {
        boot.isContainer = true;
        system.stateVersion = "26.11";
        services.fuffies = {
          enable = true;
          ledger = "/srv/finance/main.beancount";
          inbox = "/srv/finance/inbox";
          hostNames = [ "fuffies.example.com" ];
          oidc = {
            issuer = "https://id.example.com";
            clientSecretFile = "/run/secrets/fuffies";
          };
        };
      }
    ];
  };
  inherit (nixos.config.systemd.units."fuffies.service") unit;
in
pkgs.runCommand "fuffies-module-check" { } ''
  grep -q 'ExecStart=.*/bin/fuffies --host 127.0.0.1 --port 5050' ${unit}/fuffies.service
  grep -q 'LoadCredential=oidc:/run/secrets/fuffies' ${unit}/fuffies.service
  touch $out
''
