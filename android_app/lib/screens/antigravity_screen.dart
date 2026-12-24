import 'dart:async';

import 'package:flutter/material.dart';

import '../models/antigravity_queue_model.dart';
import '../models/antigravity_task_model.dart';
import '../repositories/connection_repository.dart';
import '../services/antigravity_service.dart';
import '../services/websocket_service.dart';
import '../widgets/antigravity_prompt_composer.dart';
import '../widgets/antigravity_task_details.dart';
import '../widgets/connection_badge.dart';

class AntigravityScreen extends StatefulWidget {
  final ConnectionRepository repository;
  final AntigravityService? antigravityService;

  const AntigravityScreen({
    super.key,
    required this.repository,
    this.antigravityService,
  });

  @override
  State<AntigravityScreen> createState() => _AntigravityScreenState();
}

class _AntigravityScreenState extends State<AntigravityScreen> {
  late final AntigravityService _service;
  final TextEditingController _promptController = TextEditingController();

  AntigravityStatusModel? _status;
  List<AntigravityProjectModel> _projects = const [];
  AntigravityQueueModel? _queue;
  String? _selectedProjectId;
  String? _selectedTaskId;

  bool _loading = false;
  bool _submitting = false;
  String? _error;
  Timer? _pollTimer;
  int _reqCounter = 0;

  bool get _isConnected =>
      widget.repository.connectionState == AgentConnectionState.connected &&
      widget.repository.pairedLaptop != null &&
      widget.repository.currentSessionId != null;

  @override
  void initState() {
    super.initState();
    _service = widget.antigravityService ??
        AntigravityService(crypto: widget.repository.cryptoService);
    widget.repository.addListener(_onRepoChanged);
    if (_isConnected) {
      _initialize();
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    widget.repository.removeListener(_onRepoChanged);
    _promptController.dispose();
    _service.closeSocket();
    super.dispose();
  }

  void _onRepoChanged() {
    if (!mounted) return;
    if (_isConnected && _status == null && !_loading) {
      _initialize();
    } else if (!_isConnected) {
      _pollTimer?.cancel();
      _service.closeSocket();
      setState(() {});
    } else {
      setState(() {});
    }
  }

  Future<void> _initialize() async {
    await _refreshAll();
    await _connectSocket();
  }

  Future<void> _connectSocket() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    await _service.connectSocket(
      laptop: laptop,
      sessionId: sessionId,
      onUpdate: (queue, status) {
        if (!mounted) return;
        setState(() {
          _queue = queue;
          _status = status;
        });
      },
      onProjectsUpdated: (projects) {
        if (!mounted) return;
        setState(() {
          _projects = projects;
          if (_selectedProjectId == null ||
              !projects.any((p) => p.id == _selectedProjectId)) {
            _selectedProjectId = projects.isNotEmpty ? projects.first.id : null;
          }
        });
      },
      onError: (err) {
        if (!mounted) return;
        setState(() => _error = err);
      },
      onDone: () {},
    );
  }

  Future<void> _refreshAll() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;

    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final status = await _service.getStatus(laptop: laptop, sessionId: sessionId);
      final projects = await _service.listProjects(laptop: laptop, sessionId: sessionId);
      final queue = await _service.getQueue(laptop: laptop, sessionId: sessionId);
      if (!mounted) return;

      String? nextProj = _selectedProjectId;
      if (nextProj == null || !projects.any((p) => p.id == nextProj)) {
        nextProj = projects.isNotEmpty ? projects.first.id : null;
      }

      setState(() {
        _status = status;
        _projects = projects;
        _queue = queue;
        _selectedProjectId = nextProj;
        if (_selectedTaskId == null && queue.tasks.isNotEmpty) {
          _selectedTaskId = queue.tasks.first.taskId;
        }
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _launchAntigravity([String? projectId]) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    setState(() => _error = null);
    try {
      final st = await _service.launch(
        laptop: laptop,
        sessionId: sessionId,
        projectId: projectId,
      );
      if (mounted) setState(() => _status = st);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _submitPrompt() async {
    if (_submitting) return;
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    final projectId = _selectedProjectId;
    final prompt = _promptController.text.trim();
    if (laptop == null || sessionId == null || projectId == null || prompt.isEmpty) {
      return;
    }

    setState(() {
      _submitting = true;
      _error = null;
    });
    try {
      _reqCounter += 1;
      final reqId = 'ag-${DateTime.now().millisecondsSinceEpoch}-$_reqCounter';
      final task = await _service.submitTask(
        laptop: laptop,
        sessionId: sessionId,
        projectId: projectId,
        prompt: prompt,
        clientRequestId: reqId,
      );
      if (!mounted) return;
      _promptController.clear();
      setState(() {
        _selectedTaskId = task.taskId;
      });
      await _refreshAll();
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  Future<void> _toggleQueue() async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    try {
      final q = (_queue?.state ?? 'running') == 'running'
          ? await _service.pauseQueue(laptop: laptop, sessionId: sessionId)
          : await _service.resumeQueue(laptop: laptop, sessionId: sessionId);
      if (mounted) setState(() => _queue = q);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _cancelTask(String taskId) async {
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    try {
      await _service.cancelTask(laptop: laptop, sessionId: sessionId, taskId: taskId);
      await _refreshAll();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _moveTaskUp(AntigravityTaskModel task, int index) async {
    if (index <= 0) return;
    final laptop = widget.repository.pairedLaptop;
    final sessionId = widget.repository.currentSessionId;
    if (laptop == null || sessionId == null) return;
    try {
      final q = await _service.reorderTask(
        laptop: laptop,
        sessionId: sessionId,
        taskId: task.taskId,
        newPosition: task.queuePosition > 1 ? task.queuePosition - 1 : 1,
      );
      if (mounted) setState(() => _queue = q);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Antigravity IDE'),
        actions: [
          IconButton(
            tooltip: 'Refresh',
            onPressed: _isConnected && !_loading ? _refreshAll : null,
            icon: const Icon(Icons.refresh),
          ),
          Padding(
            padding: const EdgeInsets.only(right: 16),
            child: ConnectionBadge(state: widget.repository.connectionState),
          ),
        ],
      ),
      body: !_isConnected ? _buildDisconnectedView() : _buildBody(),
    );
  }

  Widget _buildDisconnectedView() {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.auto_awesome, size: 56, color: Color(0xFFF87171)),
            const SizedBox(height: 16),
            const Text(
              'Laptop Disconnected',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 8),
            const Text(
              'Reconnect to your paired Windows laptop to manage Antigravity IDE.',
              textAlign: TextAlign.center,
              style: TextStyle(color: Color(0xFF94A3B8)),
            ),
            const SizedBox(height: 20),
            ElevatedButton.icon(
              onPressed: widget.repository.pairedLaptop == null
                  ? null
                  : widget.repository.reconnect,
              icon: const Icon(Icons.refresh),
              label: const Text('Reconnect'),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildBody() {
    final st = _status;
    final tasks = _queue?.tasks ?? const <AntigravityTaskModel>[];
    final qState = _queue?.state ?? st?.queueState ?? 'running';

    AntigravityTaskModel? selectedTask;
    for (final t in tasks) {
      if (t.taskId == _selectedTaskId) {
        selectedTask = t;
        break;
      }
    }

    return ListView(
      padding: const EdgeInsets.all(14),
      children: [
        if (_loading) const LinearProgressIndicator(),
        if (_error != null)
          Card(
            color: const Color(0xFF451A1A),
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Text(_error!, style: const TextStyle(fontSize: 13)),
            ),
          ),
        // Dashboard Card
        Card(
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(
                      Icons.auto_awesome,
                      color: (st?.running ?? false)
                          ? const Color(0xFF34D399)
                          : const Color(0xFF38BDF8),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        (st?.running ?? false)
                            ? 'Antigravity Running'
                            : ((st?.installed ?? false)
                                ? 'Antigravity Installed (Stopped)'
                                : 'Antigravity Status Unknown'),
                        style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
                      ),
                    ),
                    ElevatedButton.icon(
                      onPressed: () => _launchAntigravity(null),
                      icon: const Icon(Icons.open_in_new, size: 16),
                      label: const Text('Launch'),
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                Text(
                  'Workspace: ${st?.activeWorkspace ?? "None"} • Queue: ${qState.toUpperCase()}',
                  style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 12),
                ),
              ],
            ),
          ),
        ),
        const SizedBox(height: 10),
        AntigravityPromptComposer(
          projects: _projects,
          selectedProjectId: _selectedProjectId,
          onProjectChanged: (v) => setState(() => _selectedProjectId = v),
          controller: _promptController,
          submitting: _submitting,
          onSubmit: _submitPrompt,
          onOpenProject: () => _launchAntigravity(_selectedProjectId),
        ),
        const SizedBox(height: 10),
        // Queue header & Pause/Resume
        Row(
          children: [
            const Text(
              'Task Queue',
              style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
            ),
            const Spacer(),
            OutlinedButton.icon(
              onPressed: _toggleQueue,
              icon: Icon(qState == 'paused' ? Icons.play_arrow : Icons.pause, size: 16),
              label: Text(qState == 'paused' ? 'Resume Queue' : 'Pause Queue'),
            ),
          ],
        ),
        const SizedBox(height: 6),
        if (tasks.isEmpty)
          const Card(
            child: Padding(
              padding: EdgeInsets.all(14),
              child: Text(
                'No Antigravity tasks queued yet.',
                style: TextStyle(color: Color(0xFF94A3B8), fontSize: 13),
              ),
            ),
          )
        else
          for (int i = 0; i < tasks.length; i++)
            Card(
              child: ListTile(
                selected: tasks[i].taskId == _selectedTaskId,
                title: Text(
                  tasks[i].promptText,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
                ),
                subtitle: Text(
                  '${tasks[i].projectName} • ${tasks[i].status}',
                  style: const TextStyle(fontSize: 12),
                ),
                trailing: (tasks[i].status == 'queued' || tasks[i].status == 'paused')
                    ? IconButton(
                        tooltip: 'Move Up',
                        onPressed: i > 0 ? () => _moveTaskUp(tasks[i], i) : null,
                        icon: const Icon(Icons.arrow_upward, size: 18),
                      )
                    : null,
                onTap: () => setState(() => _selectedTaskId = tasks[i].taskId),
              ),
            ),
        const SizedBox(height: 10),
        AntigravityTaskDetails(
          task: selectedTask,
          onCancel: selectedTask == null ? null : () => _cancelTask(selectedTask!.taskId),
        ),
      ],
    );
  }
}
