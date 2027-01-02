"""Shared logistics planning messages."""
import logging

log = logging.getLogger("logistics.analytics")
NEED = {
    "party": "Which customer or shipper should I use?",
    "customer": "Which customer should I use?",
    "shipper": "Which shipper should I use?",
    "warehouse": "Which warehouse is the origin?",
    "city": "Which destination city should I use?",
    "mass": "What is the parcel weight, including units?",
    "size": "What is the parcel volume, including units?",
}
