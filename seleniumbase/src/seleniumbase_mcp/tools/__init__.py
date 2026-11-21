from . import config_tools, core, devtools, network, pdf_tools, storage, tabs, testing, vision


def register_all(registry):
    core.register(registry)
    tabs.register(registry)
    network.register(registry)
    storage.register(registry)
    devtools.register(registry)
    vision.register(registry)
    pdf_tools.register(registry)
    testing.register(registry)
    config_tools.register(registry)
