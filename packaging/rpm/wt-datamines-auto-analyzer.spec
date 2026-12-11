# Build: rpmbuild -ba --define "app_version X.Y.Z" packaging/rpm/wt-datamines-auto-analyzer.spec
# (Source0 is `git archive --prefix=wt-datamines-auto-analyzer-X.Y.Z/ ... > wt-datamines-auto-analyzer-X.Y.Z.tar.gz`)
%global appid io.github.pixtolero.WtDataminesAutoAnalyzer
%{!?app_version:%global app_version 0.0.0}

Name:           wt-datamines-auto-analyzer
Version:        %{app_version}
Release:        1%{?dist}
Summary:        War Thunder datamine watcher and analyzer
License:        MIT
URL:            https://github.com/pixtolero/wt-datamines-auto-analyzer
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
Requires:       python3 >= 3.10
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       python3-requests
Recommends:     git-core
Recommends:     diffutils

%description
Watches the War Thunder datamine repository and turns every commit into a
readable analysis (new vehicles, BR changes, events, economy, weapons...),
with a GTK4 interface, a tray icon and Discord notifications.

%prep
%autosetup

%build

%install
DESTDIR=%{buildroot} ./install.sh --prefix /usr

%files
%license LICENSE
%{_bindir}/wt-datamines-auto-analyzer
%{_bindir}/wt-datamines-watch
%{_datadir}/wt-datamines-auto-analyzer/
%{_datadir}/applications/%{appid}.desktop
%{_datadir}/metainfo/%{appid}.metainfo.xml
%{_datadir}/icons/hicolor/*/apps/%{appid}*

%changelog
* Fri Dec 11 2026 Pixtolero <pixtolero@users.noreply.github.com> - %{version}-1
- See CHANGELOG.md in the project
