{ lib
, stdenv
, python3
, wrapGAppsHook4
, gobject-introspection
, gtk4
, libadwaita
, glib
, git
, diffutils
}:

let
  pythonEnv = python3.withPackages (ps: [ ps.pygobject3 ps.requests ]);
  versionLine = lib.findFirst (l: lib.hasPrefix "__version__ = " l) ''__version__ = "0.0.0"''
    (lib.splitString "\n" (builtins.readFile ../../wt_datamine_watch.py));
in
stdenv.mkDerivation {
  pname = "wt-datamines-auto-analyzer";
  version = builtins.head (builtins.match ''__version__ = "([^"]+)".*'' versionLine);

  src = lib.cleanSource ../..;

  nativeBuildInputs = [ wrapGAppsHook4 gobject-introspection ];
  buildInputs = [ gtk4 libadwaita glib pythonEnv ];

  dontBuild = true;

  # install.sh lays the files out like every other package (bin/, share/...); then /usr becomes $out
  # and the launchers use the Python that has PyGObject and requests.
  installPhase = ''
    runHook preInstall
    stage=$(mktemp -d)
    DESTDIR=$stage bash ./install.sh --prefix /usr
    mkdir -p $out
    cp -r $stage/usr/. $out/
    # only the paths the launchers point to ("/usr/share/..."), not their "#!/usr/bin/env bash" line
    substituteInPlace $out/bin/wt-datamines-auto-analyzer $out/bin/wt-datamines-watch \
      --replace-fail '"/usr/share/' "\"$out/share/" \
      --replace-fail "exec python3" "exec ${pythonEnv}/bin/python3"
    substituteInPlace $out/share/applications/io.github.pixtolero.WtDataminesAutoAnalyzer.desktop \
      --replace-quiet /usr/bin/ $out/bin/
    runHook postInstall
  '';

  # git and diff speed up the analysis of very large commits
  preFixup = ''
    gappsWrapperArgs+=(--prefix PATH : ${lib.makeBinPath [ git diffutils ]})
  '';

  meta = {
    description = "War Thunder datamine watcher and analyzer (GTK4 / libadwaita)";
    homepage = "https://github.com/pixtolero/wt-datamines-auto-analyzer";
    license = lib.licenses.mit;
    mainProgram = "wt-datamines-auto-analyzer";
    platforms = lib.platforms.linux;
  };
}
