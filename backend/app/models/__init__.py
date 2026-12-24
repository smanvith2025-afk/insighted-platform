"""Central ORM model registry importing all 46 physical tables."""

from app.modules.academic.models import (
    AcademicResource,
    Branch,
    College,
    CollegeBranch,
    Course,
    Semester,
    StudentChecklistItem,
    Subject,
)
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import (
    IdVerificationRequest,
    StudentProfile,
    User,
)
from app.modules.budget.models import (
    Budget,
    Project,
    ProjectComponent,
    ShoppingList,
    ShoppingListItem,
)
from app.modules.compatibility.models import ProductCompatibility, SoftwareRequirement
from app.modules.discovery.models import (
    Brand,
    Product,
    ProductCategory,
    ProductMedia,
    ProductVariant,
)
from app.modules.marketplace.models import (
    EquipmentBooking,
    GroupBuy,
    GroupBuyPledge,
    LabAsset,
    MarketplaceListing,
    Rental,
)
from app.modules.notifications.models import (
    MaintenanceSchedule,
    Notification,
    PriceAlert,
)
from app.modules.pricing.models import Discount, Offer, PriceHistory, Seller
from app.modules.recommendations.models import Recommendation, RecommendationExplanation
from app.modules.reviews.models import (
    BrandReliabilityStat,
    Review,
    ReviewAuthenticityAssessment,
    ReviewSource,
    StudentExperience,
)
from app.modules.specifications.models import ProductSpecification, SourceProvenance

__all__ = [
    "AcademicResource",
    "AuditLog",
    "Branch",
    "Brand",
    "BrandReliabilityStat",
    "Budget",
    "College",
    "CollegeBranch",
    "Course",
    "Discount",
    "EquipmentBooking",
    "GroupBuy",
    "GroupBuyPledge",
    "IdVerificationRequest",
    "LabAsset",
    "MaintenanceSchedule",
    "MarketplaceListing",
    "Notification",
    "Offer",
    "PriceAlert",
    "PriceHistory",
    "Product",
    "ProductCategory",
    "ProductCompatibility",
    "ProductMedia",
    "ProductSpecification",
    "ProductVariant",
    "Project",
    "ProjectComponent",
    "Recommendation",
    "RecommendationExplanation",
    "Rental",
    "Review",
    "ReviewAuthenticityAssessment",
    "ReviewSource",
    "Seller",
    "Semester",
    "ShoppingList",
    "ShoppingListItem",
    "SoftwareRequirement",
    "SourceProvenance",
    "StudentChecklistItem",
    "StudentExperience",
    "StudentProfile",
    "Subject",
    "User",
]
