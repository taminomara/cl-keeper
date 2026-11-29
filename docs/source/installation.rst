Installation
============

With PipX
---------

Install PipX_, then install ``cl-keeper``:

.. code-block:: console

    $ pipx install cl-keeper

.. _PipX: https://pipx.pypa.io/stable/


With Pip
--------

If you develop a python project, you can list ``cl-keeper`` as your development
dependency in ``pyproject.toml``:

.. code-block:: toml

    [dependency-groups]
    dev = [
        "cl-keeper~=1.0",
    ]

Python 3.12 or higher is required.


With pre-commit
---------------

`Pre-commit`_ can download and install ``cl-keeper`` on its own.
See :ref:`pre-commit-usage` for details.

.. _Pre-commit: https://pre-commit.com/


Setting up autocompletion
-------------------------

Changelog keeper comes with pre-completion scripts for Bash, Zsh, Fish, and PowerShell.
To install them, simply run :cli:flag:`clk --completions`.
