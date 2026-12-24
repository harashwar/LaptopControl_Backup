import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../repositories/connection_repository.dart';
import '../../../services/websocket_service.dart';
import '../../../widgets/connection_badge.dart';
import '../models/file_item.dart';
import '../services/file_manager_service.dart';
import '../widgets/file_breadcrumb.dart';
import '../widgets/file_grid_item.dart';
import '../widgets/file_list_item.dart';
import '../widgets/file_transfer_card.dart';
import 'file_details_screen.dart';

class FileManagerScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final FileManagerService? fileService;

  const FileManagerScreen({
    super.key,
    required this.repository,
    this.fileService,
  });

  @override
  State<FileManagerScreen> createState() => _FileManagerScreenState();
}

class _FileManagerScreenState extends State<FileManagerScreen> {
  static const _pickerChannel =
      MethodChannel('com.example.laptop_control/file_picker');

  late final FileManagerService _service;

  List<ApprovedRoot> _roots = const [];
  ApprovedRoot? _selectedRoot;
  String _currentRelPath = '';
  List<FileItem> _items = const [];
  bool _isGridView = false;
  String _sortBy = 'name';
  bool _descending = false;
  bool _loading = false;
  String? _error;

  bool _searchMode = false;
  final _searchController = TextEditingController();

  // Clipboard for copy / move
  FileItem? _clipboardItem;
  bool _clipboardIsMove = false;

  ActiveTransferProgress? _activeTransfer;

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  @override
  void initState() {
    super.initState();
    _service = widget.fileService ??
        FileManagerService(crypto: widget.repository.cryptoService);
    widget.repository.addListener(_onRepoChanged);
    if (_isConnected) {
      _loadRoots();
    }
  }

  @override
  void dispose() {
    widget.repository.removeListener(_onRepoChanged);
    _searchController.dispose();
    super.dispose();
  }

  void _onRepoChanged() {
    if (!mounted) return;
    if (_isConnected && _roots.isEmpty && !_loading) {
      _loadRoots();
    }
    setState(() {});
  }

  Future<void> _loadRoots() async {
    if (!_isConnected) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final roots = await _service.listRoots(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
      );
      if (!mounted) return;
      setState(() {
        _roots = roots;
        if (roots.isNotEmpty) {
          _selectedRoot = roots.firstWhere(
            (r) => r.dirId == _selectedRoot?.dirId,
            orElse: () => roots.first,
          );
        } else {
          _selectedRoot = null;
          _items = const [];
        }
        _loading = false;
      });
      if (_selectedRoot != null) {
        await _loadDirectory(_currentRelPath);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e.toString();
      });
    }
  }

  Future<void> _loadDirectory(String relPath) async {
    final root = _selectedRoot;
    if (!_isConnected || root == null) return;
    setState(() {
      _loading = true;
      _error = null;
      _searchMode = false;
    });
    try {
      final res = await _service.listDirectory(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: root.dirId,
        relPath: relPath,
        sortBy: _sortBy,
        descending: _descending,
      );
      if (!mounted) return;
      setState(() {
        _currentRelPath = res.relPath;
        _items = res.items;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e.toString();
      });
    }
  }

  Future<void> _runSearch(String query) async {
    final root = _selectedRoot;
    if (!_isConnected || root == null || query.trim().isEmpty) return;
    setState(() {
      _loading = true;
      _error = null;
      _searchMode = true;
    });
    try {
      final items = await _service.search(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: root.dirId,
        query: query.trim(),
        relPath: _currentRelPath,
      );
      if (!mounted) return;
      setState(() {
        _items = items;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e.toString();
      });
    }
  }

  Future<void> _createFolderDialog() async {
    final root = _selectedRoot;
    if (root == null) return;
    final ctrl = TextEditingController();
    final name = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('New Folder'),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          decoration: const InputDecoration(hintText: 'Folder name'),
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
            child: const Text('Create'),
          ),
        ],
      ),
    );
    if (name == null || name.isEmpty) return;
    try {
      await _service.createFolder(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: root.dirId,
        parentRelPath: _currentRelPath,
        folderName: name,
      );
      await _loadDirectory(_currentRelPath);
    } catch (e) {
      _showSnack(e.toString(), isError: true);
    }
  }

  Future<void> _renameDialog(FileItem item) async {
    final ctrl = TextEditingController(text: item.name);
    final newName = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Rename Item'),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          decoration: const InputDecoration(hintText: 'New name'),
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
            child: const Text('Rename'),
          ),
        ],
      ),
    );
    if (newName == null || newName.isEmpty || newName == item.name) return;
    try {
      await _service.renameItem(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: item.rootId,
        relPath: item.relPath,
        newName: newName,
      );
      await _loadDirectory(_currentRelPath);
    } catch (e) {
      _showSnack(e.toString(), isError: true);
    }
  }

  Future<void> _deleteWithConfirmation(FileItem item) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete ${item.isDir ? 'Folder' : 'File'}?'),
        content: Text(
          'Permanently delete "${item.name}" on your Windows laptop? This cannot be undone.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
                backgroundColor: const Color(0xFF991B1B)),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;
    try {
      await _service.deleteItem(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: item.rootId,
        relPath: item.relPath,
      );
      await _loadDirectory(_currentRelPath);
    } catch (e) {
      _showSnack(e.toString(), isError: true);
    }
  }

  Future<void> _pasteClipboard() async {
    final clip = _clipboardItem;
    final destRoot = _selectedRoot;
    if (clip == null || destRoot == null) return;
    try {
      await _service.copyOrMove(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        isMove: _clipboardIsMove,
        sourceRootId: clip.rootId,
        sourceRelPath: clip.relPath,
        destRootId: destRoot.dirId,
        destParentRelPath: _currentRelPath,
      );
      if (!mounted) return;
      setState(() => _clipboardItem = null);
      _showSnack(_clipboardIsMove ? 'Moved successfully' : 'Copied successfully');
      await _loadDirectory(_currentRelPath);
    } catch (e) {
      _showSnack(e.toString(), isError: true);
    }
  }

  Future<void> _downloadItem(FileItem item) async {
    if (item.isDir) return;
    final token = TransferCancelToken();
    setState(() {
      _activeTransfer = ActiveTransferProgress(
        fileName: item.name,
        direction: 'download',
        transferred: 0,
        total: item.sizeBytes,
        onCancel: () => token.cancel(),
      );
    });
    try {
      final saved = await _service.downloadFile(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: item.rootId,
        relPath: item.relPath,
        fileName: item.name,
        cancelToken: token,
        onProgress: (rec, tot) {
          if (!mounted) return;
          setState(() {
            _activeTransfer = ActiveTransferProgress(
              fileName: item.name,
              direction: 'download',
              transferred: rec,
              total: tot,
              onCancel: () => token.cancel(),
            );
          });
        },
      );
      if (!mounted) return;
      setState(() => _activeTransfer = null);
      _showSnack('Saved to ${saved.path}');
    } catch (e) {
      if (!mounted) return;
      setState(() => _activeTransfer = null);
      _showSnack(e.toString(), isError: true);
    }
  }

  Future<void> _pickAndUpload() async {
    final root = _selectedRoot;
    if (root == null) return;
    try {
      final picked =
          await _pickerChannel.invokeMapMethod<String, dynamic>('pickFile');
      if (picked == null) return;
      final localPath = picked['path'] as String;
      final fileName = picked['name'] as String;
      final file = File(localPath);
      final total = await file.length();

      final token = TransferCancelToken();
      setState(() {
        _activeTransfer = ActiveTransferProgress(
          fileName: fileName,
          direction: 'upload',
          transferred: 0,
          total: total,
          onCancel: () => token.cancel(),
        );
      });

      await _service.uploadFile(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: root.dirId,
        parentRelPath: _currentRelPath,
        localFile: file,
        fileName: fileName,
        cancelToken: token,
        onProgress: (sent, tot) {
          if (!mounted) return;
          setState(() {
            _activeTransfer = ActiveTransferProgress(
              fileName: fileName,
              direction: 'upload',
              transferred: sent,
              total: tot,
              onCancel: () => token.cancel(),
            );
          });
        },
      );
      if (!mounted) return;
      setState(() => _activeTransfer = null);
      _showSnack('Uploaded $fileName');
      await _loadDirectory(_currentRelPath);
    } catch (e) {
      if (!mounted) return;
      setState(() => _activeTransfer = null);
      _showSnack(e.toString(), isError: true);
    }
  }

  Future<void> _openDetails(FileItem item) async {
    try {
      final meta = await _service.getMetadata(
        laptop: widget.repository.pairedLaptop!,
        sessionId: widget.repository.currentSessionId!,
        rootId: item.rootId,
        relPath: item.relPath,
      );
      if (!mounted) return;
      Navigator.of(context).push(
        MaterialPageRoute(
          builder: (_) => FileDetailsScreen(
            metadata: meta,
            onDownload: item.isDir ? null : () => _downloadItem(item),
          ),
        ),
      );
    } catch (e) {
      _showSnack(e.toString(), isError: true);
    }
  }

  void _handleItemAction(FileItem item, String action) {
    switch (action) {
      case 'details':
        _openDetails(item);
        break;
      case 'download':
        _downloadItem(item);
        break;
      case 'rename':
        _renameDialog(item);
        break;
      case 'copy':
        setState(() {
          _clipboardItem = item;
          _clipboardIsMove = false;
        });
        _showSnack('Copied "${item.name}" — navigate & tap Paste');
        break;
      case 'move':
        setState(() {
          _clipboardItem = item;
          _clipboardIsMove = true;
        });
        _showSnack('Ready to move "${item.name}" — navigate & tap Paste');
        break;
      case 'delete':
        _deleteWithConfirmation(item);
        break;
    }
  }

  void _showSnack(String msg, {bool isError = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(msg),
        backgroundColor: isError ? const Color(0xFF991B1B) : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('File Manager'),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: ConnectionBadge(state: widget.repository.connectionState),
          ),
          IconButton(
            tooltip: _isGridView ? 'List View' : 'Grid View',
            icon: Icon(_isGridView ? Icons.view_list : Icons.grid_view),
            onPressed: () => setState(() => _isGridView = !_isGridView),
          ),
          PopupMenuButton<String>(
            icon: const Icon(Icons.sort),
            onSelected: (val) {
              setState(() {
                if (_sortBy == val) {
                  _descending = !_descending;
                } else {
                  _sortBy = val;
                  _descending = false;
                }
              });
              _loadDirectory(_currentRelPath);
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'name', child: Text('Sort by Name')),
              PopupMenuItem(value: 'size', child: Text('Sort by Size')),
              PopupMenuItem(value: 'modified', child: Text('Sort by Date')),
              PopupMenuItem(value: 'type', child: Text('Sort by Type')),
            ],
          ),
        ],
      ),
      body: !_isConnected
          ? const Center(
              child: Padding(
                padding: EdgeInsets.all(24),
                child: Text(
                  'Connect to your paired Windows laptop to browse approved folders.',
                  textAlign: TextAlign.center,
                  style: TextStyle(color: Color(0xFF94A3B8)),
                ),
              ),
            )
          : Column(
              children: [
                if (_roots.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
                    child: Row(
                      children: [
                        Expanded(
                          child: DropdownButtonFormField<String>(
                            initialValue: _selectedRoot?.dirId,
                            decoration: const InputDecoration(
                              labelText: 'Approved Folder',
                              isDense: true,
                              border: OutlineInputBorder(),
                            ),
                            items: _roots
                                .map((r) => DropdownMenuItem(
                                      value: r.dirId,
                                      child: Text(r.label),
                                    ))
                                .toList(),
                            onChanged: (val) {
                              if (val == null) return;
                              final picked =
                                  _roots.firstWhere((r) => r.dirId == val);
                              setState(() {
                                _selectedRoot = picked;
                                _currentRelPath = '';
                              });
                              _loadDirectory('');
                            },
                          ),
                        ),
                        const SizedBox(width: 8),
                        IconButton(
                          tooltip: 'Refresh',
                          icon: const Icon(Icons.refresh),
                          onPressed: () => _loadDirectory(_currentRelPath),
                        ),
                      ],
                    ),
                  ),
                if (_selectedRoot != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                    child: Row(
                      children: [
                        Expanded(
                          child: TextField(
                            controller: _searchController,
                            decoration: InputDecoration(
                              hintText: 'Search in ${_selectedRoot!.label}...',
                              isDense: true,
                              prefixIcon: const Icon(Icons.search),
                              suffixIcon: _searchMode
                                  ? IconButton(
                                      icon: const Icon(Icons.clear),
                                      onPressed: () {
                                        _searchController.clear();
                                        _loadDirectory(_currentRelPath);
                                      },
                                    )
                                  : null,
                              border: const OutlineInputBorder(),
                            ),
                            onSubmitted: _runSearch,
                          ),
                        ),
                      ],
                    ),
                  ),
                if (_selectedRoot != null && !_searchMode)
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                    child: Align(
                      alignment: Alignment.centerLeft,
                      child: FileBreadcrumb(
                        rootLabel: _selectedRoot!.label,
                        relPath: _currentRelPath,
                        onNavigate: _loadDirectory,
                      ),
                    ),
                  ),
                if (_clipboardItem != null)
                  Container(
                    color: const Color(0xFF1E293B),
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                    child: Row(
                      children: [
                        Expanded(
                          child: Text(
                            '${_clipboardIsMove ? 'Move' : 'Copy'}: ${_clipboardItem!.name}',
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        TextButton(
                          onPressed: () => setState(() => _clipboardItem = null),
                          child: const Text('Clear'),
                        ),
                        ElevatedButton(
                          onPressed: _pasteClipboard,
                          child: const Text('Paste Here'),
                        ),
                      ],
                    ),
                  ),
                if (_activeTransfer != null)
                  FileTransferCard(transfer: _activeTransfer!),
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.all(12),
                    child: Text(_error!,
                        style: const TextStyle(color: Color(0xFFF87171))),
                  ),
                Expanded(
                  child: _loading
                      ? const Center(child: CircularProgressIndicator())
                      : _roots.isEmpty
                          ? Center(
                              child: Padding(
                                padding: const EdgeInsets.all(24),
                                child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    const Text(
                                      'No approved directories configured on Windows.\nAdd a folder in the Windows Agent "File Access & System" tab.',
                                      textAlign: TextAlign.center,
                                      style: TextStyle(color: Color(0xFF94A3B8)),
                                    ),
                                    const SizedBox(height: 12),
                                    ElevatedButton.icon(
                                      onPressed: _loadRoots,
                                      icon: const Icon(Icons.refresh),
                                      label: const Text('Refresh Roots'),
                                    ),
                                  ],
                                ),
                              ),
                            )
                          : _items.isEmpty
                              ? const Center(
                                  child: Text('Folder is empty',
                                      style:
                                          TextStyle(color: Color(0xFF94A3B8))),
                                )
                              : _isGridView
                                  ? GridView.builder(
                                      padding: const EdgeInsets.all(12),
                                      gridDelegate:
                                          const SliverGridDelegateWithFixedCrossAxisCount(
                                        crossAxisCount: 3,
                                        crossAxisSpacing: 8,
                                        mainAxisSpacing: 8,
                                        childAspectRatio: 0.9,
                                      ),
                                      itemCount: _items.length,
                                      itemBuilder: (_, idx) {
                                        final item = _items[idx];
                                        return FileGridItem(
                                          item: item,
                                          onTap: () {
                                            if (item.isDir) {
                                              _loadDirectory(item.relPath);
                                            } else {
                                              _openDetails(item);
                                            }
                                          },
                                          onLongPress: () => _openDetails(item),
                                        );
                                      },
                                    )
                                  : ListView.separated(
                                      itemCount: _items.length,
                                      separatorBuilder: (_, __) =>
                                          const Divider(height: 1),
                                      itemBuilder: (_, idx) {
                                        final item = _items[idx];
                                        return FileListItem(
                                          item: item,
                                          onTap: () {
                                            if (item.isDir) {
                                              _loadDirectory(item.relPath);
                                            } else {
                                              _openDetails(item);
                                            }
                                          },
                                          onDetails: () => _openDetails(item),
                                          onAction: (act) =>
                                              _handleItemAction(item, act),
                                        );
                                      },
                                    ),
                ),
              ],
            ),
      floatingActionButton: _isConnected && _selectedRoot != null
          ? Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                FloatingActionButton.small(
                  heroTag: 'new_folder',
                  tooltip: 'New Folder',
                  onPressed: _createFolderDialog,
                  child: const Icon(Icons.create_new_folder),
                ),
                const SizedBox(height: 10),
                FloatingActionButton(
                  heroTag: 'upload_file',
                  tooltip: 'Upload File',
                  onPressed: _pickAndUpload,
                  child: const Icon(Icons.upload_file),
                ),
              ],
            )
          : null,
    );
  }
}
