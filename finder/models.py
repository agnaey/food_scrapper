from django.db import models


class Restaurant(models.Model):
    """One sheet of the 'missing photos' workbook (one restaurant)."""
    name = models.CharField(max_length=200, unique=True)
    imported_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Dish(models.Model):
    """A menu item that needs a photo, and the photo chosen for it."""
    STATUS_MISSING = 'missing'
    STATUS_SAVED = 'saved'
    STATUS_SKIPPED = 'skipped'
    STATUS_CHOICES = [(STATUS_MISSING, 'Needs a photo'), (STATUS_SAVED, 'Photo saved'),
                      (STATUS_SKIPPED, 'Skipped')]

    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE, related_name='dishes')
    row = models.PositiveIntegerField(help_text='Row order in the sheet (No. column)')
    item = models.CharField(max_length=300)
    category = models.CharField(max_length=200, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    dashboard_page = models.PositiveIntegerField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_MISSING)
    image_url = models.TextField(blank=True)
    source = models.CharField(max_length=40, blank=True)          # Talabat / Noon / Pasted link
    source_dish = models.CharField(max_length=300, blank=True)    # dish name at the source
    source_restaurant = models.CharField(max_length=200, blank=True)
    saved_file = models.CharField(max_length=400, blank=True)     # path under MEDIA_ROOT
    resolution = models.CharField(max_length=20, blank=True)
    saved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['restaurant__name', 'row']
        unique_together = [('restaurant', 'row')]

    def __str__(self):
        return f'{self.restaurant.name} #{self.row} {self.item}'

    @property
    def media_url(self):
        return f'/media/{self.saved_file}' if self.saved_file else ''


class Vendor(models.Model):
    """A Talabat restaurant branch whose menu has been read."""
    branch_id = models.BigIntegerField(unique=True)
    name = models.CharField(max_length=200)
    cuisines = models.CharField(max_length=300, blank=True)
    slug = models.CharField(max_length=200, blank=True)
    area_id = models.IntegerField(default=0)
    item_count = models.IntegerField(default=0)
    menu_fetched_at = models.DateTimeField(null=True, blank=True)
    error = models.CharField(max_length=300, blank=True)

    def __str__(self):
        return self.name


class MenuItem(models.Model):
    """A dish with a photo on a Talabat menu."""
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name='items')
    talabat_id = models.BigIntegerField()
    name = models.CharField(max_length=300)
    description = models.CharField(max_length=500, blank=True)
    section = models.CharField(max_length=200, blank=True)
    image_url = models.TextField()
    norm = models.CharField(max_length=400, db_index=True)   # normalised words, see matching.normalise

    class Meta:
        unique_together = [('vendor', 'talabat_id')]

    def __str__(self):
        return self.name

    def thumb(self, width=360):
        return f'{self.image_url}?width={width}'
