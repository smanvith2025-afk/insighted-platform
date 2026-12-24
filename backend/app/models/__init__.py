"""Central ORM model registry importing all 51 physical tables (Phase 3 Checkpoint B)."""

from app.modules.academic.models import (
    AcademicResource,
    AcademicYear,
    Branch,
    College,
    CollegeBranch,
    Course,
    DegreeProgramme,
    Semester,
    StudentChecklistItem,
    Subject,
)
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import (
    AuthRefreshToken,
    EmailVerificationChallenge,
    IdVerificationRequest,
    PasswordResetToken,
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
    "AcademicYear",
    "AuditLog",
    "AuthRefreshToken",
    "Branch",
    "Brand",
    "BrandReliabilityStat",
    "Budget",
    "College",
    "CollegeBranch",
    "Course",
    "DegreeProgramme",
    "Discount",
    "EmailVerificationChallenge",
    "EquipmentBooking",
    "GroupBuy",
    "GroupBuyPledge",
    "IdVerificationRequest",
    "LabAsset",
    "MaintenanceSchedule",
    "MarketplaceListing",
    "Notification",
    "Offer",
    "PasswordResetToken",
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
