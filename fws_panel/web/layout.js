// The shared robot panel layout: one tab list, in one order, for every robot.
//
// The ABB paint cell's panel is the base. Every robot panel shows these same
// tabs in this same order, with dividers in the same places. A tab this robot
// cannot offer is not removed: it stays in its place, greyed out, and says
// why. Some slots are named for the cell's duty (the ABB's "Paint Setup" is
// "Sanding Setup" here); the position and the job of the slot do not change.
//
// The canonical list also lives in the robotics-ops repository
// (contracts/panel-layout/panel-tabs.json). Change both together.

export const LAYOUT_VERSION = 1;

/**
 * [slot id, icon, label on this robot, group].
 * Groups are separated by a divider, as on the ABB panel.
 */
export const SLOTS = [
  ['home', 'rpi-home', 'Overview', 'run'],
  ['operation', 'rpi-run-op', 'Operation', 'run'],
  ['status', 'rpi-monitor', 'Monitor', 'run'],
  ['reports', 'rpi-reports', 'Reports', 'run'],
  ['controls', 'rpi-sliders', 'Manual Control', 'setup'],
  ['control', 'rpi-sliders-v', 'Control Center', 'setup'],
  ['paint', 'rpi-layers', 'Sanding Setup', 'setup'],
  ['coats', 'rpi-sliders', 'Recipe Setup', 'setup'],
  ['paintcheck', 'rpi-scan', 'Quality Check', 'setup'],
  ['teach', 'rpi-teach', 'Jog / Teach', 'setup'],
  ['profiles', 'rpi-folder', 'Profiles', 'library'],
  ['sequences', 'rpi-workflow', 'Sequences', 'library'],
  ['engineering', 'rpi-system', 'Robot Engineering', 'system'],
  ['camera', 'rpi-camera', 'Camera', 'system'],
  ['users', 'rpi-users', 'Users', 'system'],
];

/** The ABB name of each slot, shown in the greyed tab's tooltip and the
 *  "same place as" line, so people moving between robots find their way. */
export const ABB_NAMES = {
  home: 'Overview', operation: 'Operation', status: 'Monitor', reports: 'Reports',
  controls: 'Manual Control', control: 'Control Center', paint: 'Paint Setup',
  coats: 'Coat Setup', paintcheck: 'Paint Check', teach: 'Jog / Teach',
  profiles: 'Profiles', sequences: 'Sequences', engineering: 'Robot Engineering',
  camera: 'Camera', users: 'Users',
};

/**
 * Slots this robot cannot offer, with the reason shown to the person.
 * Everything not listed here has a working tab.
 */
export const UNAVAILABLE = {
  paintcheck: 'This cell has no inspection camera, so there is no automatic '
    + 'quality check. On the ABB cell this place holds Paint Check.',
  profiles: 'Saved setting profiles are not on this robot yet. Sanding values '
    + 'are kept as recipes in Recipe Setup.',
  camera: 'No camera is connected to this cell.',
};

/**
 * Tabs each role sees, as on the ABB panel: operators run the cell, admins
 * and engineers also set it up. A viewer only watches. The panel server
 * enforces the same split on every robot request, so hiding a tab is
 * convenience, not protection.
 */
const RUN = ['home', 'operation', 'status', 'reports'];
export const ROLE_TABS = {
  viewer: ['home', 'status', 'reports'],
  operator: RUN,
  admin: null,     // every tab
  engineer: null,  // every tab
};

export function tabsFor(role) {
  if (!(role in ROLE_TABS)) return [];
  return ROLE_TABS[role];
}
