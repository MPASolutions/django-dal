Django DAL
==========

.. image:: https://badge.fury.io/py/django-dal.svg
    :target: https://badge.fury.io/py/django-dal
    :alt: Version

.. image:: https://readthedocs.org/projects/django-dal/badge/?version=latest
    :target: https://django-dal.readthedocs.io/en/latest/
    :alt: Documentation

.. image:: https://img.shields.io/github/issues/MPASolutions/django-dal.svg
    :target: https://github.com/MPASolutions/django-dal/issues
    :alt: Issues

.. image:: https://img.shields.io/pypi/pyversions/django-dal.svg
    :target: https://img.shields.io/pypi/pyversions/django-dal.svg
    :alt: Py versions

.. image:: https://img.shields.io/badge/license-GPLv3-blue.svg
    :target: https://github.com/MPASolutions/django-dal/blob/main/LICENSE
    :alt: License


Documentation
-------------

The full documentation is at https://django-dal.readthedocs.io.


Quickstart
----------

Install Django DAL:

.. code-block:: bash

    $ pip install django-dal

Add ``django-dal`` to your ``INSTALLED_APPS``

.. code-block:: python

    INSTALLED_APPS = [
        # ...
        'django_dal',
        # ...
    ]


Running Tests
-------------

Does the code actually work?

.. code-block:: bash

    $ source <YOURVIRTUALENV>/bin/activate
    $ (myenv) $ pip install -e ".[dev]"
    $ (myenv) $ pytest


Contributors
------------

Here is a list of Django-DAL's contributors.

.. image:: https://contributors-img.web.app/image?repo=MPASolutions/django-dal
    :target: https://github.com/MPASolutions/django-dal/graphs/contributors
    :alt: Contributors
