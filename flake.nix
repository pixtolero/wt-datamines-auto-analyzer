{
  description = "War Thunder datamine watcher and analyzer (GTK4 / libadwaita)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: rec {
        wt-datamines-auto-analyzer = pkgs.callPackage ./packaging/nix/package.nix { };
        default = wt-datamines-auto-analyzer;
      });

      apps = forAll (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.default}/bin/wt-datamines-auto-analyzer";
        };
      });

      overlays.default = final: _prev: {
        wt-datamines-auto-analyzer = final.callPackage ./packaging/nix/package.nix { };
      };
    };
}
