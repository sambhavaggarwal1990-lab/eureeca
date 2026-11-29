"""Import every model so `Base.metadata` is complete (Alembic autogenerate, create_all)."""
from app.models.booking import ClassSession, Enrollment, EnrollmentStatus, SessionAttendance, SessionStatus  # noqa: F401
from app.models.catalog import (Class, ClassSchedule, ClassStatus, Skill, SkillCategory, SkillKind,  # noqa: F401
                                UserSkill)
from app.models.misc import (AdminLog, ContactSubmission, IssueStatus, Notification, Review,  # noqa: F401
                             SupportIssue)
from app.models.payment import (CommissionConfig, LedgerEntryType, LedgerKind, Payment, PaymentStatus,  # noqa: F401
                                PaymentWebhookEvent, PayoutStatus, TeacherPayout, Transaction)
from app.models.user import (AccountStatus, AuthSession, DocPurpose, DocType, EmailOTP, ReviewStatus,  # noqa: F401
                             TeacherProfile, User, UserProfile, VerificationDocument, VerificationMethod,
                             VerificationStatus)
