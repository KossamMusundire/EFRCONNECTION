from setuptools import find_packages, setup

setup(
    name="verifone_pos",
    version="0.1.0",
    description="ERPNext POS card payments via Verifone / eSocket.POS gateway",
    author="EFR Connection",
    packages=find_packages(),
    zip_safe=False,
    include_package_data=True,
    install_requires=["requests>=2.31.0"],
)
