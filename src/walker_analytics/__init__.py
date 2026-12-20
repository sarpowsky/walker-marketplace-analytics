"""Walker marketplace analytics — reusable analysis package.

Layout
------
``config``          paths, reference dates, cleaning thresholds
``io``              raw loaders and the xlsx -> csv export
``datetime_utils``  the eight-format timestamp parser
``cleaning``        per-table cleaning rules
``walker_info``     Walker Basic Info Table
``cohort``          Walker Basic Cohort Table
``eda``             service-behaviour analysis helpers
``segmentation``    unsupervised walker segmentation
``ml``              30-day passivity prediction
``viz``              shared plotting helpers
"""

from . import config  # noqa: F401

__version__ = "1.0.0"
