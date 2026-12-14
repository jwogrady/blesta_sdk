{
  description = "blesta_sdk: Python SDK and CLI for the Blesta billing API";
  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  outputs = { nixpkgs, ... }:
    let each = f: nixpkgs.lib.genAttrs [ "x86_64-linux" "aarch64-linux" ]
      (system: f nixpkgs.legacyPackages.${system});
    in {
      devShells = each (pkgs: {
        # python313 matches .python-version (3.13); the SDK supports >=3.9,
        # and CI covers the older versions.
        default = pkgs.mkShell {
          # nodejs runs pyright (`just check`); without node in PATH the pyright
          # wheel downloads one through nodeenv on first run.
          packages = [ pkgs.python313 pkgs.uv pkgs.just pkgs.git pkgs.nodejs ];
          shellHook = ''
            export UV_PYTHON="${pkgs.python313}/bin/python3"
            export UV_PYTHON_DOWNLOADS=never
            # The numpy/pandas wheels uv installs from PyPI (dev group, `data`
            # extra) link against libstdc++, which a Nix shell doesn't provide.
            export LD_LIBRARY_PATH="${pkgs.lib.makeLibraryPath [ pkgs.stdenv.cc.cc.lib ]}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
          '';
        };
      });
    };
}
