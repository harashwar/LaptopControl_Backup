import 'package:flutter/material.dart';

import '../models/antigravity_task_model.dart';

class AntigravityPromptComposer extends StatelessWidget {
  final List<AntigravityProjectModel> projects;
  final String? selectedProjectId;
  final ValueChanged<String?> onProjectChanged;
  final TextEditingController controller;
  final bool submitting;
  final VoidCallback onSubmit;
  final VoidCallback onOpenProject;

  const AntigravityPromptComposer({
    super.key,
    required this.projects,
    required this.selectedProjectId,
    required this.onProjectChanged,
    required this.controller,
    required this.submitting,
    required this.onSubmit,
    required this.onOpenProject,
  });

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Prompt Composer',
              style: TextStyle(fontSize: 15, fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 10),
            if (projects.isEmpty)
              const Text(
                'No approved projects registered on Windows. Add a project in the Windows Agent Antigravity Manager tab.',
                style: TextStyle(color: Color(0xFF94A3B8), fontSize: 12),
              )
            else
              Row(
                children: [
                  Expanded(
                    child: DropdownButtonFormField<String>(
                      initialValue: selectedProjectId,
                      isExpanded: true,
                      decoration: const InputDecoration(
                        labelText: 'Development Project',
                        isDense: true,
                        border: OutlineInputBorder(),
                      ),
                      items: projects
                          .map(
                            (p) => DropdownMenuItem(
                              value: p.id,
                              child: Text(
                                '${p.name} (${p.path})',
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(fontSize: 13),
                              ),
                            ),
                          )
                          .toList(),
                      onChanged: onProjectChanged,
                    ),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton(
                    onPressed: selectedProjectId == null ? null : onOpenProject,
                    child: const Text('Open'),
                  ),
                ],
              ),
            const SizedBox(height: 10),
            TextField(
              controller: controller,
              minLines: 2,
              maxLines: 6,
              keyboardType: TextInputType.multiline,
              decoration: const InputDecoration(
                hintText: 'Write your Antigravity prompt (requires Windows approval)...',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                OutlinedButton(
                  onPressed: controller.clear,
                  child: const Text('Clear'),
                ),
                const Spacer(),
                ElevatedButton.icon(
                  onPressed: submitting || projects.isEmpty ? null : onSubmit,
                  icon: const Icon(Icons.send, size: 17),
                  label: const Text('Submit to Queue'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
