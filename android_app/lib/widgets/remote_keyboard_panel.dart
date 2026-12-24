import 'package:flutter/material.dart';

import '../services/remote_control_service.dart';

/// Dedicated Phase 3C Remote Keyboard panel with text input, modifiers,
/// special/navigation/function keys, and common Windows shortcuts.
class RemoteKeyboardPanel extends StatefulWidget {
  final RemoteControlService controlService;
  final VoidCallback onStopKeyboard;

  const RemoteKeyboardPanel({
    super.key,
    required this.controlService,
    required this.onStopKeyboard,
  });

  @override
  State<RemoteKeyboardPanel> createState() => _RemoteKeyboardPanelState();
}

class _RemoteKeyboardPanelState extends State<RemoteKeyboardPanel> {
  final TextEditingController _textController = TextEditingController();
  final Set<String> _activeModifiers = {};
  bool _showExtraKeys = false;
  bool _showNav = false;
  bool _showFn = false;
  bool _showShortcuts = false;

  @override
  void dispose() {
    _textController.dispose();
    super.dispose();
  }

  void _sendText() {
    final text = _textController.text;
    if (text.isEmpty) return;
    widget.controlService.sendTextInput(text);
    _textController.clear();
  }

  void _toggleModifier(String mod) {
    setState(() {
      if (_activeModifiers.contains(mod)) {
        _activeModifiers.remove(mod);
        widget.controlService.sendKeyUp(mod);
      } else {
        _activeModifiers.add(mod);
        widget.controlService.sendKeyDown(mod);
      }
    });
  }

  void _sendKey(String key) {
    if (_activeModifiers.isNotEmpty) {
      final mods = _activeModifiers.toList();
      for (final m in mods) {
        widget.controlService.sendKeyUp(m);
      }
      widget.controlService.sendKeyCombination(mods, key);
      setState(() => _activeModifiers.clear());
    } else {
      widget.controlService.sendKeyCombination(const [], key);
    }
  }

  void _sendShortcut(List<String> mods, String key) {
    widget.controlService.sendKeyCombination(mods, key);
  }

  void _releaseAll() {
    widget.controlService.sendReleaseAllKeys();
    setState(() => _activeModifiers.clear());
  }

  @override
  Widget build(BuildContext context) {
    final isLandscape = MediaQuery.of(context).orientation == Orientation.landscape;
    return ConstrainedBox(
      constraints: BoxConstraints(maxHeight: isLandscape ? 150.0 : 210.0),
      child: Container(
        color: const Color(0xFF121826),
        padding: const EdgeInsets.fromLTRB(12, 6, 12, 6),
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              // Header
              Row(
                children: [
                  const Icon(Icons.keyboard, size: 15, color: Color(0xFF38BDF8)),
                  const SizedBox(width: 6),
                  const Expanded(
                    child: Text(
                      'Keyboard Control Active',
                      style: TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                        color: Color(0xFF38BDF8),
                      ),
                    ),
                  ),
                  TextButton(
                    style: TextButton.styleFrom(
                      visualDensity: VisualDensity.compact,
                      padding: const EdgeInsets.symmetric(horizontal: 8),
                    ),
                    onPressed: _releaseAll,
                    child: const Text('Release All Keys', style: TextStyle(fontSize: 11)),
                  ),
                  TextButton(
                    style: TextButton.styleFrom(
                      visualDensity: VisualDensity.compact,
                      padding: const EdgeInsets.symmetric(horizontal: 8),
                    ),
                    onPressed: widget.onStopKeyboard,
                    child: const Text(
                      'Stop Keyboard',
                      style: TextStyle(fontSize: 11, color: Color(0xFFF87171)),
                    ),
                  ),
                ],
              ),
              // Text Input Row + Backspace
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _textController,
                      minLines: 1,
                      maxLines: 2,
                      textInputAction: TextInputAction.send,
                      onSubmitted: (_) => _sendText(),
                      style: const TextStyle(fontSize: 13),
                      decoration: InputDecoration(
                        hintText: 'Type text to send to Windows...',
                        isDense: true,
                        contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                        filled: true,
                        fillColor: const Color(0xFF0B0F17),
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(10),
                          borderSide: const BorderSide(color: Color(0xFF334155)),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 6),
                  ElevatedButton.icon(
                    style: ElevatedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
                    ),
                    onPressed: _sendText,
                    icon: const Icon(Icons.send, size: 15),
                    label: const Text('Send', style: TextStyle(fontSize: 12)),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              // Primary compact keys: Backspace, Space, Enter + Extra Keys toggle
              Row(
                children: [
                  _keyBtn('Backspace', () => _sendKey('backspace')),
                  const SizedBox(width: 6),
                  Expanded(
                    child: _keyBtn('Space', () => _sendKey('space'), centered: true),
                  ),
                  const SizedBox(width: 6),
                  _keyBtn('Enter', () => _sendKey('enter')),
                  const SizedBox(width: 6),
                  _sectionToggle(
                    'More Keys',
                    _showExtraKeys,
                    () => setState(() => _showExtraKeys = !_showExtraKeys),
                  ),
                ],
              ),
              if (_showExtraKeys) ...[
                const SizedBox(height: 6),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    _keyBtn('Esc', () => _sendKey('escape')),
                    _keyBtn('Tab', () => _sendKey('tab')),
                    _modBtn('Ctrl', 'ctrl'),
                    _modBtn('Alt', 'alt'),
                    _modBtn('Shift', 'shift'),
                    _modBtn('Win', 'win'),
                    _keyBtn('Del', () => _sendKey('delete')),
                  ],
                ),
                const SizedBox(height: 6),
                Row(
                  children: [
                    _sectionToggle('Nav', _showNav, () => setState(() => _showNav = !_showNav)),
                    const SizedBox(width: 6),
                    _sectionToggle('F1–F12', _showFn, () => setState(() => _showFn = !_showFn)),
                    const SizedBox(width: 6),
                    _sectionToggle('Shortcuts', _showShortcuts, () => setState(() => _showShortcuts = !_showShortcuts)),
                  ],
                ),
              ],
              if (_showExtraKeys && _showNav) ...[
                const SizedBox(height: 6),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    _keyBtn('↑', () => _sendKey('up')),
                    _keyBtn('↓', () => _sendKey('down')),
                    _keyBtn('←', () => _sendKey('left')),
                    _keyBtn('→', () => _sendKey('right')),
                    _keyBtn('Home', () => _sendKey('home')),
                    _keyBtn('End', () => _sendKey('end')),
                    _keyBtn('PgUp', () => _sendKey('page_up')),
                    _keyBtn('PgDn', () => _sendKey('page_down')),
                    _keyBtn('Ins', () => _sendKey('insert')),
                  ],
                ),
              ],
              if (_showExtraKeys && _showFn) ...[
                const SizedBox(height: 6),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    for (int i = 1; i <= 12; i++)
                      _keyBtn('F$i', () => _sendKey('f$i')),
                  ],
                ),
              ],
              if (_showExtraKeys && _showShortcuts) ...[
                const SizedBox(height: 6),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    _keyBtn('Copy', () => _sendShortcut(['ctrl'], 'c')),
                    _keyBtn('Paste', () => _sendShortcut(['ctrl'], 'v')),
                    _keyBtn('Cut', () => _sendShortcut(['ctrl'], 'x')),
                    _keyBtn('Select All', () => _sendShortcut(['ctrl'], 'a')),
                    _keyBtn('Undo', () => _sendShortcut(['ctrl'], 'z')),
                    _keyBtn('Redo', () => _sendShortcut(['ctrl'], 'y')),
                    _keyBtn('Save', () => _sendShortcut(['ctrl'], 's')),
                    _keyBtn('Find', () => _sendShortcut(['ctrl'], 'f')),
                    _keyBtn('Alt+Tab', () => _sendShortcut(['alt'], 'tab')),
                    _keyBtn('Alt+F4', () => _sendShortcut(['alt'], 'f4')),
                    _keyBtn('Win+D', () => _sendShortcut(['win'], 'd')),
                    _keyBtn('Win+E', () => _sendShortcut(['win'], 'e')),
                  ],
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _keyBtn(String label, VoidCallback onTap, {bool centered = false}) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(8),
      child: Container(
        alignment: centered ? Alignment.center : null,
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
        decoration: BoxDecoration(
          color: const Color(0xFF1E293B),
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: const Color(0xFF334155)),
        ),
        child: Text(label, style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w500)),
      ),
    );
  }

  Widget _modBtn(String label, String modKey) {
    final active = _activeModifiers.contains(modKey);
    return InkWell(
      onTap: () => _toggleModifier(modKey),
      borderRadius: BorderRadius.circular(8),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
        decoration: BoxDecoration(
          color: active ? const Color(0xFF0369A1) : const Color(0xFF1E293B),
          borderRadius: BorderRadius.circular(8),
          border: Border.all(
            color: active ? const Color(0xFF38BDF8) : const Color(0xFF334155),
          ),
        ),
        child: Text(
          active ? '$label*' : label,
          style: TextStyle(
            fontSize: 11,
            fontWeight: FontWeight.w600,
            color: active ? Colors.white : null,
          ),
        ),
      ),
    );
  }

  Widget _sectionToggle(String label, bool active, VoidCallback onTap) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(6),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        decoration: BoxDecoration(
          color: active ? const Color(0xFF0F172A) : Colors.transparent,
          borderRadius: BorderRadius.circular(6),
          border: Border.all(
            color: active ? const Color(0xFF38BDF8) : const Color(0xFF334155),
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            fontSize: 10,
            color: active ? const Color(0xFF38BDF8) : const Color(0xFF94A3B8),
          ),
        ),
      ),
    );
  }
}
