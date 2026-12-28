// Original Kodra Build template gallery (Isaac 2026-12-27, inspired
// by template marketplaces like ThemeForest - NOT copies of paid
// templates). Tapping a card starts the normal Build plan flow with
// a complete prompt; credits charge only on Allow build.

export interface BuildTemplate {
  id: string;
  title: string;
  description: string;
  features: string[];
  /** Tailwind gradient classes for the card preview header. */
  gradient: string;
  /** Lucide icon name key, mapped in AgentChat. */
  icon: string;
  category: "Websites" | "Applications";
  prompt: string;
}

export const BUILD_TEMPLATES: BuildTemplate[] = [
  {
    id: "ecommerce",
    category: "Websites",
    title: "E-commerce Store",
    description: "Shop with cart, checkout and orders",
    features: ["Cart + checkout", "Guest checkout", "Deals"],
    gradient: "from-blue-600 to-cyan-400",
    icon: "cart",
    prompt:
      "Build a complete professional e-commerce website called TechNova selling electronics: phones, laptops, TVs, headphones, smartwatches and accessories. Premium design, perfect on mobile. Include: sticky header with search, wishlist and cart counts, hero with featured product photo, category filters, deals section with countdown, 12 product cards with matching photo, badge, star rating, price and Add to Cart, product detail modal, cart drawer with quantities and totals, checkout form that creates an order number as guest (no login), wishlist, testimonials, FAQ, newsletter and multi-column footer. Use English.",
  },
  {
    id: "streaming",
    category: "Websites",
    title: "Movie Streaming",
    description: "Netflix-style films with player",
    features: ["Video player", "My List", "No login"],
    gradient: "from-red-600 to-purple-700",
    icon: "film",
    prompt:
      "Build a complete professional movie streaming website called Zira Movies, dark cinematic premium design like Netflix, perfect on mobile. Include: sticky header with search and My List, hero featured movie with poster and Watch Now, genre filters, Trending and New Releases rows, 12 movie cards with cinema poster photos, year, rating and duration, detail modal playing a sample test video, My List saved on this device (no login), pricing plans, FAQ and footer. Use English.",
  },
  {
    id: "restaurant",
    category: "Websites",
    title: "Restaurant",
    description: "Menu, ordering and reservations",
    features: ["Menu + prices", "Reserve table", "Reviews"],
    gradient: "from-amber-500 to-red-500",
    icon: "utensils",
    prompt:
      "Build a complete professional restaurant website called Le Gourmet, warm premium design, perfect on mobile. Include: sticky header with Reserve button, hero with dish photo, menu categories with 12 dish cards (photo, description, price, Add), order drawer with total and checkout, reservation form with date, time and guests plus success message, about the chef section, customer reviews, opening hours and location, newsletter and footer. Use English.",
  },
  {
    id: "football-blog",
    category: "Websites",
    title: "Football Blog",
    description: "News, fixtures and teams worldwide",
    features: ["News articles", "Fixtures", "Kinyarwanda"],
    gradient: "from-emerald-500 to-teal-700",
    icon: "trophy",
    prompt:
      "Nubakira website ya blog y'amakuru y'umupira w'amaguru, amakipe yo ku isi hose, mu Kinyarwanda, wowe ushakire izina ryiza. Premium design ikora neza kuri telefoni: hero n'inkuru ikomeye, categories, inkuru 9 zifite amafoto ajyanye n'umupira, article reader ifunguka, fixtures z'iki cyumweru, table y'amakipe, search, newsletter, footer yuzuye.",
  },
  {
    id: "portfolio",
    category: "Websites",
    title: "Portfolio",
    description: "Personal brand, projects, contact",
    features: ["Projects", "Skills", "Testimonials"],
    gradient: "from-violet-600 to-fuchsia-500",
    icon: "briefcase",
    prompt:
      "Build a complete professional portfolio website for a web developer, premium modern design, perfect on mobile. Include: sticky nav, hero with name, role, photo and Hire me button, about section, skills with progress bars, 6 project cards with photos, tags and detail modal, services, stats counters, testimonials, pricing packages, FAQ, contact form with success message and footer with socials. Use English.",
  },
  {
    id: "saas",
    category: "Websites",
    title: "SaaS Landing",
    description: "Product landing with pricing",
    features: ["Pricing plans", "FAQ", "No login"],
    gradient: "from-indigo-600 to-blue-400",
    icon: "rocket",
    prompt:
      "Build a complete professional SaaS landing page for a project management app called FlowDesk, premium design with gradient hero, perfect on mobile. Include: sticky nav with Get started, hero with product dashboard visual and stats, logos/trust row, features grid, how it works steps, pricing with monthly/yearly toggle (Free, Pro, Team), testimonials, FAQ accordion, call-to-action section, newsletter and multi-column footer. Use English.",
  },
  {
    id: "dashboard",
    category: "Applications",
    title: "Dashboard App",
    description: "Stats, charts and data table",
    features: ["Charts", "Table search", "Login"],
    gradient: "from-slate-700 to-cyan-600",
    icon: "chart",
    prompt:
      "Build a complete professional admin dashboard web app called KodraBoard, premium design, perfect on mobile. Include: sidebar/topbar navigation, Sign up / Log in / Log out, stat cards with change badges, revenue chart (bars and line), orders data table with search, sort and status badges, recent activity list, top products, settings/profile form with save success, notifications panel and footer status row. Use English.",
  },
  {
    id: "booking",
    category: "Websites",
    title: "Booking / Hotel",
    description: "Rooms, availability and booking",
    features: ["Room cards", "Booking form", "Reviews"],
    gradient: "from-sky-500 to-emerald-400",
    icon: "calendar",
    prompt:
      "Build a complete professional hotel booking website called Lakeview Hotel, premium calm design, perfect on mobile. Include: sticky header with Book now, hero with hotel photo and booking search (check-in, check-out, guests), 8 room cards with photo, size, amenities, rating and price per night, room detail modal, booking form with total calculation and confirmation number, amenities section, guest reviews, gallery, FAQ, newsletter (no login, guest booking) and footer. Use English.",
  },

  { id: "business", category: "Websites", title: "Business Website", description: "Company, services, team, contact", features: ["Services", "Team", "Testimonials"], gradient: "from-blue-800 to-sky-500", icon: "briefcase", prompt: "Build a complete professional business website for a consulting company, premium design, perfect on mobile. Include: sticky nav, hero with office photo and stats, services grid, about and team, case studies, testimonials, pricing packages, FAQ, contact form with success, newsletter and multi-column footer. Use English." },
  { id: "church", category: "Websites", title: "Church Website", description: "Sermons, ministries, giving, events", features: ["Sermons", "Events", "Give"], gradient: "from-purple-700 to-amber-500", icon: "heart", prompt: "Build a complete professional church website, warm premium design, perfect on mobile. Include: nav, hero Welcome Home with Watch online, service times, ministries cards, sermons list with sample video player, events list, giving/donate form with success, prayer request form, pastor section, location and footer. Use English." },
  { id: "school", category: "Websites", title: "School Website", description: "Programs, admissions, news", features: ["Admissions", "Programs", "News"], gradient: "from-indigo-600 to-violet-400", icon: "book", prompt: "Build a complete professional school website, premium design, perfect on mobile. Include: nav, hero with students photo and Apply now, stats, about mission vision, programs grid, admissions steps with application form and success, news and events, gallery, parent testimonials, FAQ and footer. Use English." },
  { id: "school-mgmt", category: "Applications", title: "School Management", description: "Students, teachers, fees, attendance", features: ["CRUD table", "Fees", "Charts"], gradient: "from-teal-600 to-emerald-400", icon: "book", prompt: "Build a complete school management system web app, premium dashboard design, perfect on mobile. Include: Sign up / Log in / Log out, sidebar dashboard with students teachers classes fees stat cards and chart, students table with add edit delete search saved, teachers table, attendance marking, fees payments list with record payment form, reports and settings. Use English." },
  { id: "church-mgmt", category: "Applications", title: "Church Management", description: "Members, offerings, events", features: ["Members CRUD", "Offerings", "Events"], gradient: "from-fuchsia-700 to-purple-500", icon: "heart", prompt: "Build a complete church management system web app, premium dashboard design, perfect on mobile. Include: Sign up / Log in / Log out, dashboard with members offerings events stat cards and chart, members table add edit delete search, ministries groups, events management, offerings and tithes records with add form, attendance, reports and settings. Use English." },
  { id: "hospital", category: "Applications", title: "Hospital / Clinic", description: "Patients, appointments, doctors", features: ["Patients", "Appointments", "Billing"], gradient: "from-rose-600 to-orange-400", icon: "heart", prompt: "Build a complete hospital management web app, premium dashboard design, perfect on mobile. Include: Sign up / Log in / Log out, dashboard with patients appointments doctors stat cards and chart, patients table add edit delete search, appointment booking form and list with status, doctors list, departments, billing invoices list and settings. Use English." },
  { id: "crm", category: "Applications", title: "CRM System", description: "Leads, deals pipeline, customers", features: ["Pipeline", "Leads CRUD", "Reports"], gradient: "from-cyan-600 to-blue-500", icon: "chart", prompt: "Build a complete CRM web app, premium dashboard design, perfect on mobile. Include: Sign up / Log in / Log out, dashboard with leads deals revenue stat cards and chart, leads table add edit delete search with status filter, deals pipeline columns New Contacted Won Lost with move deal, customers list, tasks reminders, reports and settings. Use English." },
  { id: "finance", category: "Applications", title: "Finance Manager", description: "Income, expenses, budgets, invoices", features: ["Transactions", "Budgets", "Charts"], gradient: "from-emerald-600 to-lime-500", icon: "chart", prompt: "Build a complete finance management web app, premium dashboard design, perfect on mobile. Include: Sign up / Log in / Log out, dashboard with balance income expenses stat cards and chart, transactions table add edit delete search category filter, add income expense form, budgets with progress bars, invoices list, reports and settings. Use English." },
  { id: "inventory", category: "Applications", title: "Inventory System", description: "Stock, suppliers, low-stock alerts", features: ["Stock CRUD", "Suppliers", "Alerts"], gradient: "from-amber-600 to-yellow-500", icon: "cart", prompt: "Build a complete inventory management web app, premium dashboard design, perfect on mobile. Include: Sign up / Log in / Log out, dashboard with products stock value low stock stat cards and chart, products table add edit delete search category filter stock badges, suppliers list, stock movements, low-stock alerts, reports and settings. Use English." },
  { id: "marketplace", category: "Applications", title: "Digital Services Marketplace", description: "Services catalogue, cart, orders, custom requests", features: ["Catalogue", "Cart + checkout", "Admin"], gradient: "from-cyan-600 to-blue-700", icon: "cart", prompt: "Build a complete digital services marketplace called SkillNova Digital selling website design, school management software, church management software, branding and digital products. This is a marketplace, not a school or church management system. Include: hero, services catalogue with 12 real service cards (photo, price, delivery time, Add to Cart), service detail modal, cart drawer, guest checkout creating an order number, custom project request form, orders view, testimonials, FAQ and footer. No login unless checkout needs it. Use English." },
  { id: "agency", category: "Websites", title: "Creative Agency", description: "Work, services, team, contact", features: ["Case studies", "Services", "Team"], gradient: "from-fuchsia-600 to-purple-700", icon: "briefcase", prompt: "Build a complete creative agency website, bold premium design, perfect on mobile. Include: hero, selected work grid with photos, services, process, team, testimonials, pricing packages, FAQ, contact form with success and footer. No login. Use English." },
  { id: "real-estate", category: "Websites", title: "Real Estate", description: "Listings, search, viewing requests", features: ["Listings", "Filters", "Enquiry"], gradient: "from-emerald-600 to-teal-700", icon: "briefcase", prompt: "Build a complete real estate website, premium design, perfect on mobile. Include: hero with search, 12 property listings with photos, price, beds, baths and location, filters, property detail modal, request a viewing form with success, agents, testimonials and footer. No login. Use English." },
  { id: "learning", category: "Applications", title: "Online Learning", description: "Courses, lessons, progress", features: ["Courses", "Lessons", "Progress"], gradient: "from-indigo-600 to-cyan-500", icon: "book", prompt: "Build a complete online learning platform web app, premium design, perfect on mobile. Include: course catalogue with 9 courses (photo, level, lessons, price), course detail with curriculum, lesson player view, progress tracking saved on device, search and category filters, pricing and footer. Guest browsing first. Use English." },
  { id: "game", category: "Applications", title: "Browser Game", description: "Playable game with score and levels", features: ["Playable", "Score", "Levels"], gradient: "from-violet-600 to-pink-600", icon: "trophy", prompt: "Build a complete playable browser game web app, fun premium design, perfect on mobile with touch controls. Include: start screen, real playable game loop on canvas, score, lives, levels, pause, game over and restart, high score saved on device, instructions and footer. No login. Use English." },
];

// Phase 03 design style picker: Auto = Kodra picks by industry;
// a chosen style is sent with the prompt ("Design style: X") and the
// design engine applies its tokens. Ids match design_engine.py.
export const BUILD_STYLES = [
  { id: "auto", label: "Auto style" },
  { id: "minimalist", label: "Minimalist" },
  { id: "corporate", label: "Corporate" },
  { id: "luxury", label: "Luxury" },
  { id: "saas", label: "SaaS" },
  { id: "editorial", label: "Editorial" },
  { id: "portfolio", label: "Creative" },
  { id: "ecommerce", label: "E-commerce" },
  { id: "education", label: "Education" },
  { id: "healthcare", label: "Healthcare" },
  { id: "fintech", label: "Fintech" },
  { id: "church", label: "Church" },
  { id: "mobile-first", label: "Mobile-first" },
] as const;
