// Kore notification dock: replaces the popup of end-4. uninstall-dock.sh restores the original.
import qs
import qs.modules.common
import qs.services
import QtQuick
import Quickshell
import Quickshell.Wayland
import Quickshell.Hyprland

Scope {
    id: notificationPopup

    PanelWindow {
        id: root
        readonly property var forced: Config.options.notifications.forceMonitor ?? Config.options.notifications.monitor
        visible: (Notifications.popupList.length > 0 || dock.leaving) && !GlobalStates.screenLocked
        screen: Quickshell.screens.find(s => s.name === (forced?.enable ? forced.name : Hyprland.focusedMonitor?.name)) ?? null

        WlrLayershell.namespace: "quickshell:notificationPopup"
        WlrLayershell.layer: WlrLayer.Overlay
        exclusiveZone: 0
        anchors.top: true  // Without left and right, the compositor centers it under the workspaces.

        // The window keeps its size while the card grows; only the card takes the pointer.
        implicitWidth: dock.expandedWidth + Appearance.sizes.elevationMargin * 2
        implicitHeight: dock.maximumHeight + Appearance.sizes.elevationMargin * 2
        color: "transparent"
        mask: Region {
            item: dock
        }

        NotificationDock {
            id: dock
            anchors.horizontalCenter: parent.horizontalCenter
        }
    }
}
