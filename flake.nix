{
  description = "Fuffies: a personal finance app on top of a Beancount ledger";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs =
    {
      self,
      nixpkgs,
      flake-utils,
    }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      eachSystem = flake-utils.lib.eachSystem systems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
          fuffies = pkgs.callPackage ./nix/package.nix { };
          woob = pkgs.callPackage ./nix/woob.nix { };
        in
        {
          packages = {
            default = fuffies;
            inherit fuffies woob;
            docker = pkgs.callPackage ./nix/container.nix { inherit fuffies; };
          };

          # The package build runs the tests.
          checks = {
            inherit fuffies;
            woob = pkgs.callPackage ./nix/woob-check.nix { inherit fuffies woob; };
            module = import ./nix/module-check.nix {
              inherit nixpkgs system;
              module = self.nixosModules.default;
            };
          };

          devShells.default = pkgs.mkShell {
            packages = [
              (pkgs.python3.withPackages (
                p:
                fuffies.passthru.requirements p
                ++ [
                  p.pytest
                  p.reportlab
                ]
              ))
              pkgs.deadnix
              pkgs.nixfmt
              pkgs.ruff
              pkgs.statix
            ];
          };

          formatter = pkgs.nixfmt-tree;
        }
      );
    in
    eachSystem
    // {
      nixosModules.default =
        { lib, pkgs, ... }:
        {
          imports = [ ./nix/module.nix ];
          services.fuffies = {
            package = lib.mkDefault self.packages.${pkgs.stdenv.hostPlatform.system}.default;
            woob.package = lib.mkDefault self.packages.${pkgs.stdenv.hostPlatform.system}.woob;
          };
        };

      hydraJobs = nixpkgs.lib.genAttrs systems (system: {
        packages = self.packages.${system};
        inherit (self.checks.${system}) module woob;
      });
    };
}
