"""Install isolated settings before unittest imports any application module."""

from tests.helpers import install_test_configuration

install_test_configuration()
