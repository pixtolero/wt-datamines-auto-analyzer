# Without flakes: nix-build   (or  nix-env -if .)
{ pkgs ? import <nixpkgs> { } }:
pkgs.callPackage ./packaging/nix/package.nix { }
