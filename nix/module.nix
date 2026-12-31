{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.fuffies;
  inherit (lib) mkOption types;
  toml = pkgs.formats.toml { };
  homes = [
    "/home/"
    "/root/"
  ];
  isFile = value: lib.isAttrs value && lib.attrNames value == [ "file" ];
  # Secrets reach the service as credentials, only their place is in the store.
  credential =
    name: value: if isFile value then { file = "$CREDENTIALS_DIRECTORY/${name}"; } else value;
  secretsOf =
    prefix: values:
    lib.mapAttrsToList (key: value: "${prefix}-${key}:${value.file}") (
      lib.filterAttrs (_: isFile) values
    );
  hide = prefix: lib.mapAttrs (key: credential "${prefix}-${key}");
  sources = lib.imap0 (n: source: {
    values = hide "source-${toString n}" source;
    secrets = secretsOf "source-${toString n}" source;
  }) cfg.sources;
  logos = lib.filterAttrs (_: file: file != null) {
    LOGO_DEV_KEY = cfg.logos.logoDevKeyFile;
    LOGO_DEV_SECRET = cfg.logos.logoDevSecretFile;
    BRANDFETCH_ID = cfg.logos.brandfetchIdFile;
  };
  settings = {
    source = map (s: s.values) sources;
  }
  // lib.optionalAttrs (cfg.ai != { }) { ai = hide "ai" cfg.ai; }
  // lib.optionalAttrs (cfg.vault != { }) { vault = hide "vault" cfg.vault; };
in
{
  options.services.fuffies = {
    enable = lib.mkEnableOption "Fuffies, a personal finance app on top of a Beancount ledger";

    package = mkOption {
      type = types.package;
      description = "The Fuffies package.";
    };

    ledger = mkOption {
      type = types.path;
      example = "/srv/finance/ledger/main.beancount";
      description = "The Beancount ledger. Fuffies only reads it.";
    };

    host = mkOption {
      type = types.str;
      default = "127.0.0.1";
      description = "Address to listen on. Put a reverse proxy with TLS in front.";
    };

    port = mkOption {
      type = types.port;
      default = 5050;
      description = "Port to listen on.";
    };

    hostNames = mkOption {
      type = types.nonEmptyListOf types.str;
      example = [ "fuffies.example.com" ];
      description = "Names people open it under. Sign-in works on these only.";
    };

    user = mkOption {
      type = types.str;
      default = "fuffies";
      description = "User to run as. It must be able to read the ledger. The default one is created.";
    };

    group = mkOption {
      type = types.str;
      default = "fuffies";
      description = "Group to run as.";
    };

    inbox = mkOption {
      type = types.nullOr types.path;
      default = null;
      example = "/srv/finance/inbox";
      description = "Folder for files added in the app. Without it the app takes none.";
    };

    folders = mkOption {
      type = types.listOf types.path;
      default = [ ];
      example = [ "/srv/statements" ];
      description = "Folders people may let the app watch. It only reads them.";
    };

    sources = mkOption {
      type = types.listOf toml.type;
      default = [ ];
      example = lib.literalExpression ''
        [
          {
            kind = "homeassistant";
            name = "Home Assistant";
            url = "http://homeassistant.local:8123";
            token.file = "/run/secrets/home-assistant";
            entities = [ "sensor.checking_balance" ];
            accounts."DE89370400440532013000" = "Assets:Bank:Checking";
          }
        ]
      '';
      description = "Where bookings come from besides the ledger. Sources can be added in the app too.";
    };

    ai = mkOption {
      inherit (toml) type;
      default = { };
      example = lib.literalExpression ''
        {
          url = "http://localhost:11434/v1";
          model = "qwen3";
        }
      '';
      description = "OpenAI-compatible server for PDF statements that Fuffies cannot read by itself, such as scans. It gets their full text.";
    };

    vault = mkOption {
      inherit (toml) type;
      default = { };
      example = lib.literalExpression ''
        {
          url = "https://vault.example.com:24871";
          ca.file = "/run/secrets/rbw-ca.pem";
          cert.file = "/run/secrets/rbw-client.pem";
          key.file = "/run/secrets/rbw-client-key.pem";
        }
      '';
      description = "Remote API of rbw-agent. Sources can then take a login from the vault: `password.rbw = \"<item id>\"`.";
    };

    logos = {
      logoDevKeyFile = mkOption {
        type = types.nullOr types.path;
        default = null;
        description = "File with the publishable key (pk_) of logo.dev. Browsers load logos with it.";
      };
      logoDevSecretFile = mkOption {
        type = types.nullOr types.path;
        default = null;
        description = "File with the secret key (sk_) of logo.dev. With it Fuffies looks for logos by name.";
      };
      brandfetchIdFile = mkOption {
        type = types.nullOr types.path;
        default = null;
        description = "File with the client id of Brandfetch, to look for logos and to show them without logo.dev.";
      };
    };

    woob = {
      enable = lib.mkEnableOption "BoursoBank and LCL through Woob (LGPL), as sources of the kind `woob`";
      package = mkOption {
        type = types.package;
        description = "Woob's Python as `bin/python` and its bank modules in `modules/`.";
      };
    };

    oidc = {
      issuer = mkOption {
        type = types.str;
        example = "https://id.example.com/oauth2/openid/fuffies";
        description = "OpenID Connect issuer.";
      };
      clientId = mkOption {
        type = types.str;
        default = "fuffies";
        description = "OAuth2 client id.";
      };
      clientSecretFile = mkOption {
        type = types.path;
        description = "File with the client secret.";
      };
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.woob.enable || !lib.any (source: source.kind or "" == "woob") cfg.sources;
        message = "services.fuffies.sources has a source of the kind woob: set services.fuffies.woob.enable.";
      }
    ];

    users = lib.mkIf (cfg.user == "fuffies") {
      users.fuffies = {
        isSystemUser = true;
        inherit (cfg) group;
      };
      groups.fuffies = { };
    };

    systemd.tmpfiles.rules = lib.optional (
      cfg.inbox != null
    ) "d ${cfg.inbox} 0700 ${cfg.user} ${cfg.group} - -";

    systemd.services.fuffies = {
      description = "Fuffies, personal finance";
      wantedBy = [ "multi-user.target" ];
      wants = [ "network-online.target" ];
      after = [
        "network-online.target"
        "systemd-tmpfiles-setup.service"
      ];
      unitConfig.RequiresMountsFor = [ (dirOf cfg.ledger) ];
      environment = {
        FUFFIES_LEDGER = cfg.ledger;
        FUFFIES_DATABASE = "/var/lib/fuffies/fuffies.sqlite";
        FUFFIES_HOSTS = toString cfg.hostNames;
        FUFFIES_OIDC_ISSUER = cfg.oidc.issuer;
        FUFFIES_OIDC_CLIENT = cfg.oidc.clientId;
        FUFFIES_OIDC_SECRET_FILE = "%d/oidc";
      }
      // lib.mapAttrs' (name: _: lib.nameValuePair "FUFFIES_${name}_FILE" "%d/${name}") logos
      // lib.optionalAttrs (cfg.inbox != null) { FUFFIES_INBOX = cfg.inbox; }
      // lib.optionalAttrs cfg.woob.enable { FUFFIES_WOOB = cfg.woob.package; }
      // lib.optionalAttrs (cfg.folders != [ ]) {
        FUFFIES_FOLDERS = lib.concatStringsSep ":" cfg.folders;
      }
      // lib.optionalAttrs (cfg.sources != [ ] || cfg.ai != { } || cfg.vault != { }) {
        FUFFIES_SOURCES = toml.generate "fuffies-sources.toml" settings;
      };
      serviceConfig = {
        ExecStart = "${lib.getExe cfg.package} --host ${cfg.host} --port ${toString cfg.port}";
        LoadCredential = [
          "oidc:${cfg.oidc.clientSecretFile}"
        ]
        ++ lib.concatMap (s: s.secrets) sources
        ++ secretsOf "ai" cfg.ai
        ++ secretsOf "vault" cfg.vault
        ++ lib.mapAttrsToList (name: file: "${name}:${file}") logos;
        User = cfg.user;
        Group = cfg.group;
        StateDirectory = "fuffies";
        StateDirectoryMode = "0700";
        UMask = "0077";
        Restart = "on-failure";
        RestartSec = 3;

        ProtectSystem = "strict";
        # Of the home folders and of other processes it sees nothing but what it was given: when it
        # runs as the owner of the ledger, their keys and agents must stay out of its reach.
        ProtectHome = "tmpfs";
        PrivatePIDs = true;
        BindReadOnlyPaths = map (path: "-${path}") (
          lib.filter (path: lib.any (home: lib.hasPrefix home path) homes) (
            cfg.folders ++ [ (dirOf cfg.ledger) ]
          )
        );
        BindPaths = lib.optional (
          cfg.inbox != null && lib.any (home: lib.hasPrefix home cfg.inbox) homes
        ) cfg.inbox;
        InaccessiblePaths = [
          "-/run/secrets"
          "-/run/secrets.d"
        ];
        ReadWritePaths = lib.optional (cfg.inbox != null) cfg.inbox;
        CapabilityBoundingSet = "";
        LockPersonality = true;
        MemoryDenyWriteExecute = true;
        NoNewPrivileges = true;
        PrivateDevices = true;
        PrivateTmp = true;
        ProtectClock = true;
        ProtectControlGroups = true;
        ProtectHostname = true;
        ProtectKernelLogs = true;
        ProtectKernelModules = true;
        ProtectKernelTunables = true;
        ProtectProc = "invisible";
        RestrictAddressFamilies = [
          "AF_INET"
          "AF_INET6"
          "AF_UNIX"
        ];
        RestrictNamespaces = true;
        RestrictRealtime = true;
        RestrictSUIDSGID = true;
        SystemCallArchitectures = "native";
        SystemCallFilter = [
          "@system-service"
          "~@privileged"
        ];
      };
    };
  };
}
