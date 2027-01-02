"""Register the task classes configured by each game's GardenPilot entry point."""

from importlib import import_module


def _component(entry):
    module_path, class_name = entry
    return getattr(import_module(module_path), class_name)


class TaskManager:
    def __init__(self, task_executor, app, trigger_tasks=(), onetime_tasks=(), scene=None):
        self.task_executor = task_executor
        self.app = app
        self.debug = app.debug
        self.task_map = {}
        self.task_errors = {}
        self.imported_scripts = {}
        self.scene = _component(scene)() if scene else None
        task_executor.scene = self.scene
        task_executor.trigger_tasks = self.init_tasks(trigger_tasks)
        task_executor.onetime_tasks = self.init_tasks(onetime_tasks)
        for task in task_executor.get_all_tasks():
            task.post_init()

    def init_tasks(self, entries):
        enabled_language = self.app.locale.name()
        tasks = []
        for entry in entries:
            task = _component(entry)(executor=self.task_executor, app=self.app)
            task.after_init(executor=self.task_executor, scene=self.scene)
            if not task.supported_languages or enabled_language in task.supported_languages:
                tasks.append(task)
        return tasks
