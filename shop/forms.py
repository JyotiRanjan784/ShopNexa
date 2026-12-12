
from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.forms import PasswordChangeForm


class CustomerProfileForm(forms.ModelForm):

    class Meta:
        model = User

        fields = [
            'username',
            'first_name',
            'last_name',
            'email',
        ]

        widgets = {
            'username': forms.TextInput(attrs={
                'class': 'form-control',
            }),

            'first_name': forms.TextInput(attrs={
                'class': 'form-control',
            }),

            'last_name': forms.TextInput(attrs={
                'class': 'form-control',
            }),

            'email': forms.EmailInput(attrs={
                'class': 'form-control',
            }),
        }


class OrderCancellationForm(forms.Form):

    cancellation_reason = forms.CharField(
        label='Reason for cancellation',
        max_length=500,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 4,
            'placeholder': 'Please tell us why you want to cancel this order.'
        })
    )